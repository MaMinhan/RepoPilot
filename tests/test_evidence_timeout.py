import asyncio
import os
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from mcp import StdioServerParameters

from app import mcp_client
from app.api.v1 import workbench
from app.core.config import Settings, get_settings


@pytest.mark.asyncio
async def test_silent_stdio_initialization_closes_process(tmp_path, monkeypatch):
    pid = tmp_path / "pid"
    params = StdioServerParameters(command=sys.executable, args=[
        "-c", "import os,sys; open(sys.argv[1],'w').write(str(os.getpid())); sys.stdin.read()", str(pid)
    ])
    monkeypatch.setattr(mcp_client, "StdioServerParameters", lambda **kw: params)
    monkeypatch.setenv("MCP_INIT_TIMEOUT", "0.3")
    monkeypatch.setattr(mcp_client, "get_settings", lambda: Settings(_env_file=None))
    async with asyncio.timeout(4):
        with pytest.raises(TimeoutError, match="MCP"):
            async with mcp_client.open_evidence_client(None):
                pytest.fail("silent process initialized")
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["tool", "revision"])
async def test_timeout_reopen_retry_and_single_terminal_event(stage, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "mcp_tool_timeout", 0.03)
    monkeypatch.setattr(settings, "revision_timeout", 0.15)
    workbench.initialize()
    with workbench.database() as db:
        db.execute("INSERT INTO runs(id,url,phase,original,error) VALUES (?,?,?,?,?)",
                   ("run", "", "LangGraph 核验与修订", '{"summary":"原稿"}', None))
    workbench.initialize()
    assert workbench.detail("run")["phase"] == "中断"

    async def hang(*args):
        await asyncio.sleep(0.45)
        raise RuntimeError("missed deadline")

    async def revise(*args, **kwargs):
        if stage == "tool":
            client = mcp_client.EvidenceClient(SimpleNamespace(call_tool=hang), None)
            await client.call("initial_review", "read_evidence", evidence_id="chunk-1")
        await hang()

    monkeypatch.setattr(workbench, "revise_task", revise)
    await workbench.retry_revision("run")
    with pytest.raises(HTTPException) as duplicate:
        await workbench.retry_revision("run")
    assert duplicate.value.status_code == 409
    await asyncio.gather(*workbench.workers)
    workbench.initialize()
    saved = workbench.detail("run")
    assert "超时" in saved["error"]
    assert ("MCP" in saved["error"]) == (stage == "tool")
    assert saved["phase"] == "报告已生成 · 核验待处理"
    kinds = ["attempt", "tool", "duration"] if stage == "tool" else ["attempt", "duration"]
    assert [e["kind"] for e in saved["events"]] == kinds

    async def success(*args, **kwargs):
        return SimpleNamespace(model_dump_json=lambda: '{"status":"unchanged"}')

    monkeypatch.setattr(workbench, "revise_task", success)
    await workbench.retry_revision("run")
    await asyncio.gather(*workbench.workers)
    done = workbench.detail("run")
    assert done["phase"] == "已完成" and done["error"] is None
    assert done["original"] == {"summary": "原稿"}
    assert [e["kind"] for e in done["events"]] == kinds + ["attempt", "duration"]


@pytest.mark.asyncio
async def test_initialized_stdio_tool_timeout_closes_process(tmp_path, monkeypatch):
    pid = tmp_path / "pid"
    server = """
import json, os, sys
with open(sys.argv[1], "w") as f:
    f.write(str(os.getpid()))
for line in sys.stdin:
    msg = json.loads(line)
    if msg.get("method") == "initialize":
        result = {"protocolVersion": msg["params"]["protocolVersion"], "capabilities": {},
                  "serverInfo": {"name": "silent", "version": "1"}}
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)
"""
    params = StdioServerParameters(command=sys.executable, args=["-c", server, str(pid)])
    monkeypatch.setattr(mcp_client, "StdioServerParameters", lambda **kw: params)
    monkeypatch.setattr(get_settings(), "mcp_tool_timeout", 0.05)
    async with asyncio.timeout(4):
        with pytest.raises(mcp_client.EvidenceTimeout, match="调用超时"):
            async with mcp_client.open_evidence_client(None) as client:
                await client.call("initial_review", "read_evidence", evidence_id="chunk-1")
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)


@pytest.mark.asyncio
async def test_cancelled_revision_is_retryable_without_restart(monkeypatch):
    workbench.initialize()
    with workbench.database() as db:
        db.execute("INSERT INTO runs(id,url,phase,original,error) VALUES (?,?,?,?,?)",
                   ("cancel", "", "中断", '{"summary":"原稿"}', "中断"))
    started = asyncio.Event()

    async def block(*args, **kwargs):
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(workbench, "revise_task", block)
    worker = asyncio.create_task(workbench.execute("cancel", revision_only=True))
    workbench.update("cancel", phase="重新核验", error=None)
    await asyncio.wait_for(started.wait(), 2)
    worker.cancel()
    with pytest.raises(asyncio.CancelledError):
        await worker
    run = workbench.detail("cancel")
    assert run["phase"] == "报告已生成 · 核验待处理" and run["error"]
    assert run["original"]["summary"] == "原稿"
    assert [e["kind"] for e in run["events"]] == ["attempt", "duration"]
