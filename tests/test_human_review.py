import asyncio
from types import SimpleNamespace

import httpx
import pytest

from app.api.v1 import workbench as w
from app.main import app


@pytest.mark.asyncio
@pytest.mark.parametrize("decision,phase", [("approve", "已完成"), ("reject", "已驳回")])
async def test_review_survives_restart_and_is_final(monkeypatch, decision, phase):
    w.initialize()

    async def analyze(*args, **kwargs):
        return SimpleNamespace(report=SimpleNamespace(model_dump_json=lambda: '{"summary":"原文"}'))

    async def revise(*args, **kwargs):
        return SimpleNamespace(model_dump_json=lambda: '{"status":"needs_review","report":{"summary":"候选"}}')

    monkeypatch.setattr(w, "analyze_task", analyze)
    monkeypatch.setattr(w, "revise_task", revise)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://test/api/v1/") as client:
        key = (await client.post("workbench", json={"description": "test case"})).json()["id"]
        path = "workbench/" + key
        await asyncio.gather(*w.workers)
        w.initialize()
        saved = (await client.get(path)).json()
        assert saved["phase"] == "等待人工审核"
        assert saved["review"] is None
        assert (await client.post(path + "/review", json={"decision": decision})).status_code == 422
        body = {"decision": decision, "reason": "已检查引文和缺失的条件"}
        assert (await client.post(path + "/review", json=body)).status_code == 200
        assert (await client.post(path + "/review", json=body)).status_code == 409
        w.initialize()
        done = w.detail(key)
        assert done["phase"] == phase
        assert done["result"] == saved["result"] and done["original"] == saved["original"]
        assert done["review"]["reason"] == body["reason"]
        assert done["events"][-1]["kind"] == "human_review"
