from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.db.models import AnalysisTask
from app.db.session import SessionFactory
from app.github.parser import GitHubIssueRef
from app.github.schemas import GitHubIssue, GitHubRepository
from app.services.background_task import BackgroundTaskRunner


class FakeClient:
    def __init__(self, issue: GitHubIssue) -> None:
        self.issue = issue

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def get_issue(self, _: GitHubIssueRef) -> GitHubIssue:
        return self.issue

    async def get_issue_comments(self, _: GitHubIssueRef) -> list:
        return []

    async def get_repository(self, _: GitHubIssueRef) -> GitHubRepository:
        return GitHubRepository(
            github_id=930000,
            default_branch="main",
            description="Background test repository",
            raw_payload={"id": 930000},
        )


def fake_issue() -> GitHubIssue:
    timestamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return GitHubIssue(
        github_id=930001,
        number=1,
        title="Background test issue",
        body="Issue body",
        state="open",
        author="reporter",
        labels=[],
        is_pull_request=False,
        html_url="https://github.com/background-test-owner/background-test-repo/issues/1",
        created_at=timestamp,
        updated_at=timestamp,
        closed_at=None,
        raw_payload={},
    )


@pytest.mark.asyncio
async def test_background_runner_collects_github_data_and_completes_task() -> None:
    async with SessionFactory() as session:
        now = datetime.now(timezone.utc)
        task = AnalysisTask(
            input_url="https://github.com/background-test-owner/background-test-repo/issues/1",
            owner="background-test-owner",
            repository_name="background-test-repo",
            issue_number=1,
            status="PENDING",
            requested_at=now,
            created_at=now,
            updated_at=now,
        )
        session.add(task)
        await session.commit()
        task_id = task.id

        await BackgroundTaskRunner(
            github_client_factory=lambda: FakeClient(fake_issue())
        ).run(task_id)

        session.expire_all()
        stored_task = await session.scalar(
            select(AnalysisTask).where(AnalysisTask.id == task_id)
        )

    assert stored_task is not None
    assert stored_task.status == "COMPLETED"
    assert stored_task.current_step == "completed"
    assert stored_task.repository_id is not None
    assert stored_task.issue_id is not None


@pytest.mark.asyncio
async def test_aborted_transaction_records_failure_once(monkeypatch):
    from sqlalchemy import text

    from app.api.v1 import workbench
    from app.services.task_service import TaskService

    async with SessionFactory() as session:
        task = await TaskService(session).create_task(fake_issue().html_url)
        key = task.id
    workbench.initialize()
    with workbench.database() as db:
        db.execute("INSERT INTO runs(id,url,phase) VALUES (?,?,?)", (key, task.input_url, "采集"))

    async def fail(self, task, session):
        await session.execute(text("SELECT 1 / 0 /* private_input */"))

    monkeypatch.setattr(BackgroundTaskRunner, "collect_github_data", fail)
    await workbench.execute(key)
    run = workbench.detail(key)
    assert run["phase"] == "失败"
    assert [e["kind"] for e in run["events"]] == ["duration"]
    async with SessionFactory() as session:
        saved = await session.get(AnalysisTask, key)
        assert (saved.status, saved.current_step) == ("FAILED", "failed")
        assert saved.completed_at >= saved.started_at
        assert saved.error_message == run["error"]
        assert "private_input" not in saved.error_message


@pytest.mark.asyncio
async def test_concurrent_claim_runs_collection_once(monkeypatch):
    import asyncio

    from app.services.task_service import TaskService

    async with SessionFactory() as session:
        task = await TaskService(session).create_task(fake_issue().html_url)

    # Widen the window between reading PENDING and committing RUNNING.
    from sqlalchemy.ext.asyncio import AsyncSession

    commit = AsyncSession.commit

    async def delayed_commit(session):
        await asyncio.sleep(0.05)
        await commit(session)

    monkeypatch.setattr(AsyncSession, "commit", delayed_commit)
    calls = []

    async def timeout(self, task, session):
        calls.append(task.id)
        raise TimeoutError("collection timed out")

    monkeypatch.setattr(BackgroundTaskRunner, "collect_github_data", timeout)
    await asyncio.gather(*(BackgroundTaskRunner().run(task.id) for _ in range(6)))
    assert calls == [task.id]
    async with SessionFactory() as session:
        saved = await session.get(AnalysisTask, task.id)
        assert saved.status == "FAILED"
        assert saved.completed_at >= saved.started_at
