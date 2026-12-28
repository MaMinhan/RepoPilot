import json
from types import SimpleNamespace

import pytest

from app.api.v1 import tasks
from app.services.run_events import emit


@pytest.mark.asyncio
async def test_revision_stream_emits_graph_events_before_result(monkeypatch):
    async def revise(task_id, session):
        assert task_id == "demo"
        emit("node", name="initial_review")
        emit("tool", node="initial_review", name="read_evidence", arguments={"line_count": 1})
        return SimpleNamespace(model_dump=lambda: {"status": "unchanged"})

    monkeypatch.setattr(tasks, "revise_task", revise)
    response = await tasks.stream_revision("demo")
    events = [json.loads(line) async for line in response.body_iterator]
    assert [event["kind"] for event in events] == ["node", "tool", "result"]
    assert events[-1]["data"]["status"] == "unchanged"
