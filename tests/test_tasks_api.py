import httpx
import pytest

from app.main import app
from app.services.background_task import BackgroundTaskRunner


@pytest.mark.asyncio
async def test_create_and_get_task() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        create_response = await client.post(
            "/api/v1/tasks",
            json={"issue_url": "https://github.com/task-test-owner/task-test-repo/issues/7"},
        )

        assert create_response.status_code == 201
        created = create_response.json()
        assert created["task_id"]
        assert created["status"] == "PENDING"
        assert created["owner"] == "task-test-owner"
        assert created["repository_name"] == "task-test-repo"
        assert created["issue_number"] == 7

        get_response = await client.get(f"/api/v1/tasks/{created['task_id']}")

    assert get_response.status_code == 200
    assert get_response.json()["task_id"] == created["task_id"]


@pytest.mark.asyncio
async def test_create_task_rejects_invalid_issue_url() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/tasks",
            json={"issue_url": "https://github.com/task-test-owner/task-test-repo/pull/7"},
        )

    assert response.status_code == 422
    assert "GitHub Issue" in response.json()["detail"]


@pytest.mark.asyncio
async def test_get_missing_task_returns_404() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/tasks/not-existing")

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_run_task_schedules_background_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    executed: list[str] = []

    async def fake_run(self: BackgroundTaskRunner, task_id: str) -> None:
        executed.append(task_id)

    monkeypatch.setattr(BackgroundTaskRunner, "run", fake_run)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        create_response = await client.post(
            "/api/v1/tasks",
            json={"issue_url": "https://github.com/run-test-owner/run-test-repo/issues/8"},
        )
        task_id = create_response.json()["task_id"]

        run_response = await client.post(f"/api/v1/tasks/{task_id}/run")

    assert run_response.status_code == 202
    assert run_response.json()["task_id"] == task_id
    assert executed == [task_id]


@pytest.mark.asyncio
async def test_run_missing_task_returns_404() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/v1/tasks/not-existing/run")

    assert response.status_code == 404

