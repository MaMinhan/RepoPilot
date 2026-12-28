"""Durable local workbench history, independent of the browser connection."""
import asyncio
import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from time import perf_counter
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.tasks import analyze_task, revise_task
from app.core.config import get_settings
from app.db.session import SessionFactory
from app.schemas.task import TaskCreateRequest
from app.services.background_task import BackgroundTaskRunner
from app.services.run_events import event_sink
from app.services.task_service import TaskService

router = APIRouter(prefix="/workbench", tags=["workbench"])
store = Path(get_settings().workbench_store or Path(__file__).resolve().parents[3] / ".repilot" / "history.sqlite3")
workers = set()


@contextmanager
def database():
    with closing(sqlite3.connect(store)) as db, db:
        db.row_factory = sqlite3.Row
        yield db


def initialize(*, mark_interrupted=True):
    store.parent.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, url TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP,
                phase TEXT NOT NULL, original TEXT, result TEXT, error TEXT);
            CREATE TABLE IF NOT EXISTS jobs (
                run TEXT PRIMARY KEY, ticket TEXT NOT NULL, kind TEXT NOT NULL, due INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS reviews (
                run TEXT PRIMARY KEY, decision TEXT, reason TEXT, decided_at TEXT);
            CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY, run TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS by_run ON events(run,seq);
        """)
        db.execute("BEGIN IMMEDIATE")
        if "title" not in {r[1] for r in db.execute("PRAGMA table_info(runs)")}:
            db.execute("ALTER TABLE runs ADD COLUMN title TEXT")
        if mark_interrupted:
            db.execute("""UPDATE runs SET phase='中断', error='服务重启时任务尚未完成'
                          WHERE result IS NULL AND error IS NULL AND id NOT IN (SELECT run FROM jobs)""")


def enqueue(db, key, kind):
    db.execute("INSERT OR REPLACE INTO jobs(run,ticket,kind) VALUES (?,?,?)",
               (key, str(uuid4()), kind))


async def dispatch(key, revision_only=False):
    if get_settings().redis_url:
        from app.worker import notify
        await notify()
        return
    worker = asyncio.create_task(execute(key, revision_only=revision_only))
    workers.add(worker)
    worker.add_done_callback(workers.discard)


def update(key, **values):
    with database() as db:
        db.execute("UPDATE runs SET " + ", ".join(f"{k}=?" for k in values) + " WHERE id=?",
                   (*values.values(), key))


async def execute(key, *, revision_only=False):
    def record(event):
        with database() as db:
            db.execute("INSERT INTO events(run,payload) VALUES (?,?)", (key,json.dumps(event)))

    token = event_sink.set(record)
    started = perf_counter()
    try:
        if revision_only:
            record({"kind": "attempt"})
        else:
            if get_settings().redis_url:
                update(key, phase="处理输入")
            await BackgroundTaskRunner().run(key)
            async with SessionFactory() as session:
                task = await TaskService(session).get_task(key)
                if task.status != "COMPLETED":
                    raise ValueError(task.error_message or "采集失败")
                update(key, phase="生成报告")
                original = await analyze_task(key, session, True, chinese=True)
                update(key, original=original.report.model_dump_json(), phase="LangGraph 核验与修订")
        async with SessionFactory() as session:
            async with asyncio.timeout(get_settings().revision_timeout):
                result = await revise_task(key, session, chinese=True)
        with database() as db:
            required = db.execute("SELECT 1 FROM reviews WHERE run=?", (key,)).fetchone()
            db.execute("UPDATE runs SET result=?,phase=?,error=NULL WHERE id=?",
                       (result.model_dump_json(), "等待人工审核" if required else "已完成", key))
    except (Exception, asyncio.CancelledError) as exc:
        with database() as db:
            saved = db.execute("SELECT original FROM runs WHERE id=?", (key,)).fetchone()
        phase = "报告已生成 · 核验待处理" if saved and saved["original"] else "失败"
        message = str(getattr(exc, "detail", exc))[:1000]
        if isinstance(exc, asyncio.CancelledError):
            update(key, error="任务执行被中断", phase=phase)
            raise
        if isinstance(exc, TimeoutError) and not message:
            message = "报告核验与修订超时，可从原稿重新核验"
        update(key, error=message or "任务执行失败", phase=phase)
    finally:
        record({"kind": "duration", "seconds": perf_counter() - started})
        event_sink.reset(token)


@router.post("", status_code=202)
async def launch(payload: TaskCreateRequest):
    async with SessionFactory() as session:
        try:
            task = await TaskService(session).create_task(payload.issue_url, payload.model_dump(exclude={"issue_url"}, exclude_none=True) or None)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        key = task.id
    with database() as db:
        db.execute("INSERT INTO runs(id,url,title,phase) VALUES (?,?,?,?)",
                   (key, payload.issue_url or "", (payload.description or "")[:100],
                    "等待 Worker" if get_settings().redis_url else
                    ("采集 Issue" if payload.issue_url else "诊断输入")))
        db.execute("INSERT INTO reviews(run) VALUES (?)", (key,))
        if get_settings().redis_url:
            enqueue(db, key, "workbench")
    await dispatch(key)
    return {"id": key}


@router.get("")
def history():
    with database() as db:
        return [dict(row) for row in db.execute("SELECT id,url,title,created,phase FROM runs ORDER BY rowid DESC")]


@router.get("/{key}")
def detail(key: str):
    with database() as db:
        row = db.execute("SELECT * FROM runs WHERE id=?", (key,)).fetchone()
        if row is None:
            raise HTTPException(404, "Task not found")
        run = dict(row)
        review = db.execute("SELECT decision,reason,decided_at FROM reviews WHERE run=?", (key,)).fetchone()
        run["review_required"] = review is not None
        run["review"] = dict(review) if review and review["decision"] else None
        run["events"] = [json.loads(e[0]) for e in db.execute(
            "SELECT payload FROM events WHERE run=? ORDER BY seq", (key,))]
    for name in ("original", "result"):
        if run[name]:
            run[name] = json.loads(run[name])
    return run


@router.post("/{key}/retry", status_code=202)
async def retry_revision(key: str):
    with database() as db:
        changed = db.execute(
            "UPDATE runs SET phase='重新核验',error=NULL WHERE id=? AND error IS NOT NULL AND original IS NOT NULL",
            (key,)).rowcount
        if not changed:
            raise HTTPException(409, "需要已保存原稿且上次运行未完成的任务")
        if get_settings().redis_url:
            enqueue(db, key, "workbench")
    await dispatch(key, revision_only=True)
    return {"id": key}


class ReviewDecision(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    decision: Literal["approve", "reject"]
    reason: str = Field(min_length=1, max_length=2000)


@router.post("/{key}/review")
def review_report(key: str, payload: ReviewDecision):
    phase = "已完成" if payload.decision == "approve" else "已驳回"
    with database() as db:
        changed = db.execute(
            """UPDATE runs SET phase=? WHERE id=? AND phase='等待人工审核'
               AND result IS NOT NULL AND EXISTS
               (SELECT 1 FROM reviews WHERE run=? AND decision IS NULL)""", (phase, key, key))
        if not changed.rowcount:
            raise HTTPException(409, "任务尚未进入人工审核或已处理")
        db.execute("UPDATE reviews SET decision=?,reason=?,decided_at=CURRENT_TIMESTAMP WHERE run=?",
                   (payload.decision, payload.reason, key))
        db.execute("INSERT INTO events(run,payload) VALUES (?,?)",
                   (key, json.dumps({"kind": "human_review", "decision": payload.decision})))
    return {"id": key, "phase": phase}
