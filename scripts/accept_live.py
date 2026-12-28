"""One opt-in paid acceptance run with a public fixture and isolated history."""
import argparse
import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx


async def run():
    from app.api.v1 import workbench as w
    from app.core.config import get_settings
    from app.db.session import engine
    from app.evaluation import CASES, audit
    from app.main import app
    from app.mcp_server import read_evidence

    if engine.url.database != "repilot-test" or engine.url.host != "localhost":
        raise RuntimeError("Expected localhost repilot-test")
    if not get_settings().llm_api_key:
        raise RuntimeError("No model configured")
    case = next(c for c in CASES if c["id"] == "pool-timeout")
    scope = dict(package="httpx", version="accept-" + uuid4().hex)
    with TemporaryDirectory() as folder:
        w.store = Path(folder) / "history.sqlite3"
        w.initialize()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://localhost/api/v1/") as client:
            response = await client.post("knowledge/sync", json=dict(**scope, documents=[dict(
                source_url=case["official_url"], content=case["evidence_id"] + "\n" + case["evidence"])]))
            response.raise_for_status()
            response = await client.post("workbench", json=dict(
                **scope, description=case["description"], stack_trace=case["error"]))
            response.raise_for_status()
            key = response.json()["id"]
            await asyncio.wait_for(asyncio.gather(*w.workers), 420)
            saved = (await client.get("workbench/" + key)).json()
        if not saved["result"]:
            raise RuntimeError(f"Acceptance failed at {saved['phase']} ({key})")
        result = saved["result"]
        citations = result["report"]["citations"]
        for item in citations:
            row = await read_evidence(item["evidence_id"], start_line=item["line"], line_count=1)
            if row["lines"] != [item["quote"]] or row["source_url"] != item["source_url"]:
                raise RuntimeError("Citation mismatch")
        stats = audit(saved)
        print(json.dumps(dict(model=get_settings().llm_model, **stats, nodes=result["node_trace"],
                              anchors=len(citations), phase=saved["phase"], stop=result.get("stop_reason"),
                              calls=sum(e["kind"] == "llm_usage"
                              for e in saved["events"])), ensure_ascii=False))
        if saved["phase"] != "等待人工审核" or saved["review"]:
            raise RuntimeError("Expected human review")
        if not stats["final"]["supported_citations"]:
            raise RuntimeError("No supported citation")
        if not saved["original"] or not citations or not stats["tokens"] or not result["before"]:
            raise RuntimeError("Incomplete acceptance")
    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", required=True)
    parser.parse_args()
    os.environ.update(APP_ENV="test", REDIS_URL="",
                      DATABASE_URL="postgresql+asyncpg://repilot:repilot@localhost:5432/repilot-test")
    asyncio.run(run())
