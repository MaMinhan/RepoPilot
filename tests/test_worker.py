import asyncio
import shutil
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio

from app.api.v1 import workbench as w
from app.core.config import get_settings
from app.db.session import SessionFactory
from app.services.task_service import TaskService


@pytest_asyncio.fixture
async def broker(monkeypatch):
    from app import worker

    if not shutil.which("redis-server"):
        pytest.skip("requires local redis-server")
    with tempfile.TemporaryDirectory(dir="/tmp") as root:
        sock = Path(root) / "test.sock"
        proc = subprocess.Popen(["redis-server", "--port", "0", "--unixsocket", str(sock),
                                 "--save", "", "--appendonly", "no", "--dir", root],
                                stdout=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if sock.exists():
                    break
                await asyncio.sleep(.02)
            monkeypatch.setattr(get_settings(), "redis_url", f"unix://{sock}")
            w.initialize()
            async with worker.connection() as redis:
                assert await redis.ping()
                yield redis
        finally:
            proc.terminate()
            proc.wait(timeout=5)


@pytest.mark.asyncio
async def test_lost_delivery_and_double_delivery(broker, monkeypatch):
    from app import worker
    calls = []

    async def analyze(key, *args, **kwargs):
        calls.append(key)
        await asyncio.sleep(.05)
        return SimpleNamespace(report=SimpleNamespace(model_dump_json=lambda: '{"summary":"草稿"}'))

    async def revise(*args, **kwargs):
        return SimpleNamespace(model_dump_json=lambda: '{"status":"unchanged"}')

    monkeypatch.setattr(w, "analyze_task", analyze)
    monkeypatch.setattr(w, "revise_task", revise)
    key = (await w.launch(w.TaskCreateRequest(description="sample")))["id"]
    assert not w.workers
    assert await broker.lpop(worker.QUEUE) == key
    w.initialize()
    assert not w.detail(key)["error"]
    with w.database() as db:
        db.execute("UPDATE jobs SET due=0")
    await worker.publish_due(broker)
    await broker.rpush(worker.QUEUE, key)
    await asyncio.gather(worker.consume(broker), worker.consume(broker))
    assert calls == [key]
    assert w.detail(key)["phase"] == "等待人工审核"
    with w.database() as db:
        assert db.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0


@pytest.mark.asyncio
async def test_separate_worker_process_collects_diagnostic(broker):
    import os
    import sys
    import httpx
    from app.main import app

    async with SessionFactory() as session:
        task = await TaskService(session).create_task(None, {"description": "sample"})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post(f"/api/v1/tasks/{task.id}/run")
        assert res.status_code == 202
    async with SessionFactory() as session:
        assert (await TaskService(session).get_task(task.id)).status == "PENDING"
    env = dict(os.environ, REDIS_URL=get_settings().redis_url, WORKBENCH_STORE=str(w.store),
               LLM_API_KEY="", EMBEDDING_API_KEY="", GITHUB_TOKEN="")
    proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "app.worker", "--once", env=env)
    try:
        assert await asyncio.wait_for(proc.wait(), 12) == 0
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    async with SessionFactory() as session:
        assert (await TaskService(session).get_task(task.id)).status == "COMPLETED"


@pytest.mark.asyncio
async def test_retry_is_queued_and_resumes_without_regeneration(broker, monkeypatch):
    from app import worker
    from uuid import uuid4
    key = str(uuid4())
    with w.database() as db:
        db.execute("INSERT INTO runs(id,url,phase,original,error) VALUES (?,?,?,?,?)",
                   (key, "", "中断", '{"summary":"原稿"}', "中断"))
        db.execute("INSERT INTO reviews(run) VALUES (?)", (key,))

    async def revise(*args, **kwargs):
        return SimpleNamespace(model_dump_json=lambda: '{"status":"unchanged"}')

    monkeypatch.setattr(w, "revise_task", revise)
    await w.retry_revision(key)
    assert await broker.llen(worker.QUEUE) == 1
    await worker.consume(broker)
    saved = w.detail(key)
    assert saved["original"] == {"summary": "原稿"}
    assert saved["phase"] == "等待人工审核"
    assert [e["kind"] for e in saved["events"]] == ["attempt", "duration"]


@pytest.mark.asyncio
async def test_recover_committed_report_after_interrupted_worker(broker, monkeypatch):
    from datetime import datetime, timezone
    from app import worker
    from app.db.models import AnalysisReport
    from app.services.background_task import BackgroundTaskRunner

    key = (await w.launch(w.TaskCreateRequest(description="interrupted")))["id"]
    await BackgroundTaskRunner().run(key)
    async with SessionFactory() as session:
        now = datetime.now(timezone.utc)
        session.add(AnalysisReport(task_id=key, report={"summary": "已提交"},
                                   model_name="fake", created_at=now, updated_at=now))
        await session.commit()

    async def forbid(*args, **kwargs):
        pytest.fail("regenerated a saved draft")

    async def revise(*args, **kwargs):
        assert w.detail(key)["original"]["summary"] == "已提交"
        return SimpleNamespace(model_dump_json=lambda: '{"status":"unchanged"}')

    monkeypatch.setattr(w, "analyze_task", forbid)
    monkeypatch.setattr(w, "revise_task", revise)
    await worker.consume(broker)
    assert w.detail(key)["phase"] == "等待人工审核"


@pytest.mark.asyncio
async def test_offline_redis_preserves_pending_work(broker, monkeypatch):
    from app import worker
    from redis.exceptions import ConnectionError

    async def offline(redis):
        raise ConnectionError("offline")

    with monkeypatch.context() as patch:
        patch.setattr(worker, "publish_due", offline)
        key = (await w.launch(w.TaskCreateRequest(description="offline")))["id"]
    assert w.detail(key)["phase"] == "等待 Worker"
    assert not w.workers
    await worker.publish_due(broker)
    assert await broker.lpop(worker.QUEUE) == key
