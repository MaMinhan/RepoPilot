from httpx import ASGITransport, AsyncClient
import pytest

from app.main import app
from app.schemas.rag import SearchResult
from app.services.analysis_service import build_context, build_rag_query


def test_build_rag_query_extracts_package_version_and_exception() -> None:
    diagnostic = {
        "description": "我用 Python 3.12 和 httpx 0.28.1 并发请求几个接口，运行一段时间后报 httpx.PoolTimeout。",
        "package": "httpx",
        "version": "0.28.1",
        "stack_trace": "File 'client.py', line 10, in _acquire_connection\nhttpx.PoolTimeout: ...",
    }
    query, pkg, ver = build_rag_query(diagnostic, None)
    assert pkg == "httpx"
    assert ver == "0.28.1"
    assert "httpx" in query
    assert "0.28.1" in query
    assert "PoolTimeout" in query
    assert "_acquire_connection" in query


def test_build_context_includes_rag_chunks_without_issue() -> None:
    chunks = [
        SearchResult(
            content="PoolTimeout is raised when no connection is available in the pool.",
            score=0.95,
            source_url="https://www.python-httpx.org/exceptions/#pooltimeout",
            document_id=1,
            chunk_id=42,
            chunk_index=0,
        )
    ]
    prompt, sources = build_context(
        None,
        chunks,
        12000,
        task_id="00000000-0000-0000-0000-000000000001",
        diagnostic={"description": "httpx.PoolTimeout", "package": "httpx", "version": "0.28.1"},
    )
    assert "input-00000000-0000-0000-0000-000000000001" in sources
    assert "chunk-42" in sources
    assert "PoolTimeout is raised" in prompt


@pytest.mark.asyncio
async def test_knowledge_sync_and_diagnostic_task_decoupled() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        sync_resp = await client.post(
            "/api/v1/knowledge/sync",
            json={
                "package": "httpx",
                "version": "0.28.1",
                "documents": [
                    {
                        "title": "httpx Timeouts & PoolTimeout",
                        "source_type": "doc",
                        "source_url": "https://www.python-httpx.org/advanced/timeouts/",
                        "file_path": "docs/advanced/timeouts.md",
                        "commit_sha": "abc1234",
                        "content": "PoolTimeout occurs when acquiring a connection from the pool exceeds pool timeout.",
                    }
                ],
            },
        )
        assert sync_resp.status_code == 200
        assert sync_resp.json()["documents_indexed"] == 1

        stats_before = (await client.get("/api/v1/knowledge/stats")).json()

        # Submit diagnostic task without issue_url twice
        for _ in range(2):
            task_resp = await client.post(
                "/api/v1/tasks",
                json={
                    "description": "Python 3.12 + httpx 0.28.1 报 httpx.PoolTimeout",
                    "package": "httpx",
                    "version": "0.28.1",
                },
            )
            assert task_resp.status_code == 201
            assert task_resp.json()["status"] == "PENDING"

        stats_after = (await client.get("/api/v1/knowledge/stats")).json()
        assert stats_after["documents"] == stats_before["documents"]
