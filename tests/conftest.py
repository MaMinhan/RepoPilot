import os

# Tests must never write to the real development database.
os.environ["REDIS_URL"] = ""
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "postgresql+asyncpg://repilot:repilot@localhost:5432/repilot-test"

import pytest_asyncio

from app.db.session import dispose_engine


@pytest_asyncio.fixture(autouse=True)
async def dispose_database_engine_after_test():
    yield
    await dispose_engine()


@pytest_asyncio.fixture(autouse=True)
async def isolated_workbench_history(tmp_path, monkeypatch):
    from app.api.v1 import workbench
    monkeypatch.setattr(workbench, "store", tmp_path / "history.sqlite3")
