"""Local MCP Host sessions backed by the workbench database."""
import json
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.workbench import database
from app.mcp_host import run_turn

router = APIRouter(prefix="/mcp-host/sessions", tags=["mcp-host"])


class TurnInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=16000)


@router.post("", status_code=201)
def create_session():
    key = str(uuid4())
    with database() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS mcp_host_sessions (
                   id TEXT PRIMARY KEY, turn INTEGER NOT NULL DEFAULT 0,
                   result TEXT NOT NULL DEFAULT '{}')""")
        db.execute("INSERT INTO mcp_host_sessions(id) VALUES (?)", (key,))
    return {"id": key}


def read_session(key: UUID):
    with database() as db:
        exists = db.execute("SELECT name FROM sqlite_master WHERE name='mcp_host_sessions'").fetchone()
        row = db.execute("SELECT turn,result FROM mcp_host_sessions WHERE id=?", (str(key),)).fetchone() if exists else None
    if row is None:
        raise HTTPException(404, "MCP 会话不存在")
    return row["turn"], json.loads(row["result"])


@router.get("/{key}")
def session_status(key: UUID):
    turn, result = read_session(key)
    return {"id": key, "turn": turn, "result": result}


@router.post("/{key}/turns")
async def submit_turn(key: UUID, payload: TurnInput):
    turn, previous = read_session(key)
    try:
        result = await run_turn(payload.text, previous)
    except (OSError, RuntimeError, TimeoutError, ExceptionGroup) as exc:
        raise HTTPException(503, "MCP 沙箱不可用或工具执行失败") from exc
    with database() as db:
        cursor = db.execute("UPDATE mcp_host_sessions SET turn=?,result=? WHERE id=? AND turn=?",
                            (turn + 1, json.dumps(result, ensure_ascii=False), str(key), turn))
        if not cursor.rowcount:
            raise HTTPException(409, "会话已更新，请重新提交")
    return {"id": key, "turn": turn + 1, "result": result}
