import asyncio
import json
from fastapi.responses import StreamingResponse
from app.services.run_events import event_sink
from app.db.session import SessionFactory
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import db_session
from app.agents.model import OpenAICompatibleAnalysisModel
from app.agents.verifier import Verification, review_sources
from app.mcp_client import EvidenceTimeout, open_evidence_client
from app.core.config import get_settings
from app.schemas.analysis import AnalysisReportPayload, AnalysisReportResponse
from app.schemas.rag import DocumentIndexResponse
from app.schemas.task import TaskCreateRequest, TaskResponse
from app.db.models import AnalysisReport, AnalysisTask, Issue
from app.rag.embedding import EmbeddingError, OpenAICompatibleEmbeddingModel
from app.rag.indexing import DocumentIndexingService
from app.rag.vector_store import QdrantVectorStore
from app.services.analysis_service import AnalysisService, diagnostic_text
from app.services.revision import RevisionResult, revise_report
from app.services.task_service import TaskService
from app.services.background_task import BackgroundTaskRunner


router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.post("", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
async def create_task(
    payload: TaskCreateRequest,
    session: AsyncSession = Depends(db_session),
) -> TaskResponse:
    try:
        task = await TaskService(session).create_task(payload.issue_url, payload.model_dump(exclude={"issue_url"}, exclude_none=True) or None)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return TaskResponse.model_validate(task)


@router.get("/{task_id}", response_model=TaskResponse)
async def get_task(
    task_id: str,
    session: AsyncSession = Depends(db_session),
) -> TaskResponse:
    task = await TaskService(session).get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return TaskResponse.model_validate(task)


@router.post("/{task_id}/run", response_model=TaskResponse, status_code=status.HTTP_202_ACCEPTED)
async def run_task(
    task_id: str,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(db_session),
) -> TaskResponse:
    task = await TaskService(session).get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    if task.status != "PENDING":
        raise HTTPException(status_code=409, detail="Task is not pending")

    if get_settings().redis_url:
        from app.api.v1 import workbench
        from app.worker import notify
        with workbench.database() as db:
            if db.execute("SELECT 1 FROM runs WHERE id=?", (task_id,)).fetchone():
                raise HTTPException(409, "任务已由工作台调度")
            workbench.enqueue(db, task_id, "collect")
        await notify()
    else:
        background_tasks.add_task(BackgroundTaskRunner().run, task_id)
    return TaskResponse.model_validate(task)


@router.post("/{task_id}/analyze", response_model=AnalysisReportResponse)
async def analyze_task(
    task_id: str,
    session: AsyncSession = Depends(db_session),
    use_rag: bool = False,
    chinese: bool = False,
) -> AnalysisReportResponse:
    settings = get_settings()
    if not settings.llm_api_key:
        raise HTTPException(status_code=503, detail="LLM_API_KEY is not configured")

    try:
        async with OpenAICompatibleAnalysisModel(settings) as model:
            report = await AnalysisService(session, model).analyze_task(task_id, use_rag=use_rag, chinese=chinese)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"LLM analysis failed: {exc}") from exc

    return AnalysisReportResponse(
        report_id=report.id,
        task_id=report.task_id,
        model_name=report.model_name,
        report=AnalysisReportPayload.model_validate(report.report),
    )


@router.post("/{task_id}/index", response_model=DocumentIndexResponse)
async def index_task(
    task_id: str,
    force: bool = Query(default=False),
    session: AsyncSession = Depends(db_session),
) -> DocumentIndexResponse:
    settings = get_settings()
    if not (settings.embedding_api_key or settings.llm_api_key):
        raise HTTPException(status_code=503, detail="Embedding API key is not configured")

    task = await session.scalar(
        select(AnalysisTask)
        .options(selectinload(AnalysisTask.issue).selectinload(Issue.comments))
        .where(AnalysisTask.id == task_id)
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.issue is None or task.repository_id is None:
        raise HTTPException(status_code=409, detail="Run GitHub collection before indexing")

    issue = task.issue
    comments = "\n\n".join(
        f"### Comment by {comment.author or 'unknown'}\n{comment.body}"
        for comment in issue.comments
    )
    content = f"# {issue.title}\n\n{issue.body or ''}"
    if comments:
        content += f"\n\n## Comments\n\n{comments}"

    embedding_model = OpenAICompatibleEmbeddingModel()
    vector_store = QdrantVectorStore()
    try:
        document = await DocumentIndexingService(
            session, embedding_model, vector_store
        ).index_document(
            repository_id=task.repository_id,
            source_type="issue",
            source_url=issue.html_url,
            title=issue.title,
            content=content,
            raw_metadata={"issue_number": issue.number, "issue_id": issue.id},
            force=force,
        )
        await session.refresh(document, attribute_names=["chunks"])
    except (EmbeddingError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Indexing failed: {exc}") from exc
    finally:
        await embedding_model.close()
        await vector_store.close()

    return DocumentIndexResponse(
        document_id=document.id,
        source_url=document.source_url,
        chunk_count=len(document.chunks),
        embedding_model=embedding_model.model_name,
    )


@router.post("/{task_id}/verify", response_model=Verification)
async def verify_task(task_id: str, session: AsyncSession = Depends(db_session)) -> Verification:
    row = (await session.execute(
        select(AnalysisReport, AnalysisTask.repository_id).join(AnalysisTask, AnalysisTask.id == AnalysisReport.task_id)
        .outerjoin(Issue, Issue.id == AnalysisTask.issue_id).where(AnalysisTask.id == task_id)
    )).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Analysis report not found")
    settings = get_settings()
    if not settings.llm_api_key:
        raise HTTPException(status_code=503, detail="LLM_API_KEY is not configured")
    try:
        report, repository_id = row
        async with OpenAICompatibleAnalysisModel(settings) as model, open_evidence_client(repository_id) as evidence:
            return await review_sources(report.id, AnalysisReportPayload.model_validate(report.report),
                                        model, settings.analysis_input_chars, evidence, "verify")
    except EvidenceTimeout as exc:
        raise HTTPException(504, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Verification model request failed") from exc


@router.post("/{task_id}/revise", response_model=RevisionResult)
async def revise_task(task_id: str, session: AsyncSession = Depends(db_session), chinese: bool = False) -> RevisionResult:
    row = (await session.execute(
        select(AnalysisReport, Issue, AnalysisTask).join(AnalysisTask, AnalysisTask.id == AnalysisReport.task_id)
        .outerjoin(Issue, Issue.id == AnalysisTask.issue_id).where(AnalysisTask.id == task_id)
    )).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Collected issue and analysis report required")
    report, issue, task = row
    settings = get_settings()
    if not settings.llm_api_key:
        raise HTTPException(status_code=503, detail="LLM_API_KEY is not configured")
    try:
        async with OpenAICompatibleAnalysisModel(settings) as model:
            return await revise_report(session, task.repository_id, issue.title if issue else task.diagnostic_input["description"][:500], report.id,
                                       AnalysisReportPayload.model_validate(report.report),
                                       model, settings.analysis_input_chars,
                                       package=(task.diagnostic_input or {}).get("package"),
                                       version=(task.diagnostic_input or {}).get("version"), chinese=chinese,
                                       max_rounds=settings.revision_max_rounds)
    except EvidenceTimeout as exc:
        raise HTTPException(504, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Revision provider request failed") from exc


@router.post("/{task_id}/revise/stream")
async def stream_revision(task_id: str):
    """Stream ordered NDJSON events for this request's graph execution."""
    async def events():
        queue = asyncio.Queue()

        async def produce():
            token = event_sink.set(queue.put_nowait)
            try:
                async with SessionFactory() as session:
                    result = await revise_task(task_id, session)
                    queue.put_nowait({"kind": "result", "data": result.model_dump()})
            except HTTPException as exc:
                queue.put_nowait({"kind": "error", "message": exc.detail})
            except Exception:
                queue.put_nowait({"kind": "error", "message": "Revision failed"})
            finally:
                event_sink.reset(token)
                queue.put_nowait(None)

        worker = asyncio.create_task(produce())
        try:
            while (event := await queue.get()) is not None:
                yield json.dumps(event, ensure_ascii=False) + "\n"
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    return StreamingResponse(events(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/{task_id}/input")
async def diagnostic_source(task_id: str, session: AsyncSession = Depends(db_session)):
    task = await TaskService(session).get_task(task_id)
    if task is None or not task.diagnostic_input:
        raise HTTPException(404, detail="Diagnostic input not found")
    return {"evidence_id": f"input-{task_id}", "lines": diagnostic_text(task.diagnostic_input).splitlines()}
