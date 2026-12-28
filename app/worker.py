"""Redis delivery with a durable outbox in the shared local workbench database."""
import argparse
import asyncio
import json
import logging
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select

from app.api.v1 import workbench as w
from app.core.config import get_settings
from app.db.models import AnalysisTask, AnalysisReport
from app.db.session import SessionFactory
from app.services.background_task import BackgroundTaskRunner

QUEUE = "repilot:jobs:v1"
logger = logging.getLogger(__name__)


def connection():
    url = get_settings().redis_url
    if not url:
        raise RuntimeError("Set REDIS_URL before starting the worker")
    return Redis.from_url(url, decode_responses=True, socket_connect_timeout=2, socket_timeout=5)


async def publish_due(redis):
    # A crash between claiming and publishing is repaired on the next due date.
    with w.database() as db:
        rows = db.execute("""
            UPDATE jobs SET due=unixepoch()+30 WHERE run IN (
                SELECT run FROM jobs WHERE due<=unixepoch() ORDER BY due LIMIT 100
            ) RETURNING run""").fetchall()
    if rows:
        await redis.rpush(QUEUE, *(row[0] for row in rows))


async def notify():
    try:
        async with connection() as redis:
            await publish_due(redis)
    except (RedisError, OSError):
        logger.warning("Redis unavailable, delivery retained in local outbox")


async def consume(redis):
    item = await redis.blpop(QUEUE, timeout=1)
    if item:
        await process(item[1])


async def process(key):
    # All workers share the SQLite directory. An OS lock survives a Redis
    # restart and is released automatically even if the process is killed.
    import fcntl

    try:
        if str(UUID(key)) != key:
            return
    except ValueError:
        return
    with w.store.with_name(f"worker-{key[:2]}.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        with w.database() as db:
            job = db.execute("SELECT * FROM jobs WHERE run=?", (key,)).fetchone()
        if not job:
            return
        if job["kind"] == "collect":
            await recover(key, collect_only=True)
            await BackgroundTaskRunner().run(key)
        else:
            saved = w.detail(key)
            if saved["result"] is None and saved["error"] is None:
                if not saved["original"]:
                    await recover(key)
                await w.execute(key, revision_only=bool(w.detail(key)["original"]))
        with w.database() as db:
            db.execute("DELETE FROM jobs WHERE run=? AND ticket=?", (key, job["ticket"]))


async def recover(key, collect_only=False):
    """Resume the last committed stage before issuing any new model request."""
    async with SessionFactory() as session:
        task = await session.get(AnalysisTask, key, with_for_update=True)
        if not task:
            return
        if task.status == "RUNNING" and task.current_step == "github_collection":
            task.status = "PENDING"
            await session.commit()
        elif task.status == "COMPLETED" and not collect_only:
            report = await session.scalar(select(AnalysisReport).where(AnalysisReport.task_id == key))
            if report:
                w.update(key, original=json.dumps(report.report), phase="恢复核验")


async def main(once=False):
    async with connection() as redis:
        w.initialize(mark_interrupted=False)
        while True:
            try:
                await publish_due(redis)
                await consume(redis)
            except Exception as exc:
                if once:
                    raise
                logger.error("Worker delivery deferred (%s)", type(exc).__name__)
                await asyncio.sleep(2)
            if once:
                return


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    asyncio.run(main(parser.parse_args().once))
