"""Review official documentation before adding it to the reusable knowledge base."""

import json
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.document_agent import find_documents
from app.api.deps import db_session
from app.api.v1.knowledge import KnowledgeSyncRequest, sync_knowledge_base
from app.api.v1.workbench import database

router = APIRouter(tags=["document-review"])
DATASET = Path(__file__).resolve().parents[2] / "data" / "error_cases.json"


class DocumentQuery(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    error: str = Field(min_length=1, max_length=16000)
    package: str = Field(default="", max_length=255)
    version: str = Field(default="", max_length=255)


class DocumentDecision(BaseModel):
    selected: set[int] = Field(max_length=20)


@router.get("/error-cases")
def error_cases():
    return json.loads(DATASET.read_text(encoding="utf-8"))


@router.post("/document-reviews")
async def propose(payload: DocumentQuery):
    try:
        discovery = await find_documents(payload.error, payload.package.lower(), payload.version)
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, "官方文档读取失败，请重试") from exc
    key = str(uuid4())
    documents = discovery.documents
    proposal = KnowledgeSyncRequest(package=discovery.package, version=discovery.version,
                                    documents=[doc for doc, _ in documents]) if documents else None
    if proposal:
        with database() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS document_reviews (
                id TEXT PRIMARY KEY, proposal TEXT NOT NULL, state TEXT NOT NULL)""")
            db.execute("INSERT INTO document_reviews VALUES (?, ?, 'pending')", (key, proposal.model_dump_json()))
    return {"id": key if proposal else None, "question": discovery.question, "documents": [
        {"index": i, "title": doc.title, "url": doc.source_url, "reason": reason}
        for i, (doc, reason) in enumerate(documents)]}


@router.post("/document-reviews/{key}/decision")
async def decide(key: str, payload: DocumentDecision, session: AsyncSession = Depends(db_session)):
    with database() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS document_reviews (
            id TEXT PRIMARY KEY, proposal TEXT NOT NULL, state TEXT NOT NULL)""")
        row = db.execute("SELECT proposal FROM document_reviews WHERE id=? AND state='pending'", (key,)).fetchone()
        if not row:
            raise HTTPException(409, "提案不存在或已处理")
        proposal = KnowledgeSyncRequest.model_validate_json(row["proposal"])
        if any(index < 0 or index >= len(proposal.documents) for index in payload.selected):
            raise HTTPException(422, "选择的文档不在本次提案内")
        claimed = db.execute("UPDATE document_reviews SET state='processing' WHERE id=? AND state='pending'", (key,))
        if not claimed.rowcount:
            raise HTTPException(409, "提案正在处理")
    try:
        if payload.selected:
            proposal.documents = [proposal.documents[i] for i in sorted(payload.selected)]
            result = await sync_knowledge_base(proposal, session)
            status = {"imported": result.documents_indexed}
        else:
            status = {"imported": 0}
    except Exception:
        with database() as db:
            db.execute("UPDATE document_reviews SET state='pending' WHERE id=?", (key,))
        raise
    with database() as db:
        db.execute("UPDATE document_reviews SET state='closed' WHERE id=?", (key,))
    return status
