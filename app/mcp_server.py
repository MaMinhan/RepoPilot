"""RepoPilot's local, read-only MCP interface."""

from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field
from sqlalchemy import func, select

from app.services.analysis_service import diagnostic_text
from app.db.models import AnalysisTask, ArchivedChunk, Document, DocumentChunk, Issue, IssueComment, Repository
from app.db.session import SessionFactory
from app.rag.search import knowledge_scope, retrieve_analysis_evidence

server = FastMCP("RepoPilot")
readonly = ToolAnnotations(readOnlyHint=True)
RepositoryId = Annotated[int, Field(ge=1)]
EvidenceId = Annotated[str, Field(pattern=r"^((issue|comment|chunk)-[1-9][0-9]{0,18}|input-[a-f0-9-]{36})$")]


@server.tool(annotations=readonly)
async def search_evidence(
    query: Annotated[str, Field(min_length=1, max_length=4000)],
    repository_id: RepositoryId | None = None,
    package: Annotated[str, Field(max_length=255)] | None = None,
    version: Annotated[str, Field(max_length=255)] | None = None,
) -> dict[str, Any]:
    """Search indexed evidence in one repository using hybrid retrieval and reranking."""
    async with SessionFactory() as session:
        hits = await retrieve_analysis_evidence(session, query, repository_id, package=package, version=version)
    return {"results": [{"evidence_id": f"chunk-{hit.chunk_id}", **hit.model_dump()} for hit in hits]}


@server.tool(annotations=readonly)
async def read_evidence(evidence_id: EvidenceId, repository_id: RepositoryId | None = None,
                        start_line: Annotated[int, Field(ge=1)] = 1,
                        line_count: Annotated[int, Field(ge=1, le=100)] = 20) -> dict[str, Any]:
    """Read stored evidence at one-based citation lines in the specified repository."""
    kind, raw_id = evidence_id.split("-", 1)
    key = int(raw_id) if kind != "input" else 0
    if key > 2**63 - 1:
        raise ValueError("Invalid evidence ID")
    if kind == "input":
        statement = select(AnalysisTask.diagnostic_input, AnalysisTask.id).where(AnalysisTask.id == raw_id, AnalysisTask.repository_id == repository_id)
    elif kind == "issue":
        statement = select(Issue.title + "\n" + func.coalesce(Issue.body, ""), Issue.html_url).where(
            Issue.repository_id == repository_id, Issue.github_issue_id == key)
    elif kind == "comment":
        statement = select(IssueComment.body, IssueComment.html_url).join(Issue).where(
            Issue.repository_id == repository_id, IssueComment.github_comment_id == key)
    else:
        statement = select(DocumentChunk.content, Document.source_url).join(Document).where(
            DocumentChunk.id == key
        )
        archived = select(ArchivedChunk.content, ArchivedChunk.source_url).where(
            ArchivedChunk.id == key
        )
        if repository_id is None:
            statement = statement.join(Repository, Repository.id == Document.repository_id).where(
                *knowledge_scope()
            )
            archived = archived.join(Repository, Repository.id == ArchivedChunk.repository_id).where(
                *knowledge_scope(ArchivedChunk)
            )
        else:
            statement = statement.where(Document.repository_id == repository_id)
            archived = archived.where(ArchivedChunk.repository_id == repository_id)
        statement = statement.union_all(archived)
    async with SessionFactory() as session:
        row = (await session.execute(statement)).one_or_none()
    if row is None:
        raise ValueError("Evidence not found in this repository")
    content, url = row
    if kind == "input":
        if not content:
            raise ValueError("No diagnostic input")
        content, url = diagnostic_text(content), f"/?run={raw_id}"
    lines = content.splitlines()
    if start_line > len(lines):
        raise ValueError("Requested line is outside this evidence")
    return {"evidence_id": evidence_id, "source_url": url, "start_line": start_line,
            "total_lines": len(lines), "lines": lines[start_line - 1:start_line - 1 + line_count]}


if __name__ == "__main__":
    server.run(transport="stdio")
