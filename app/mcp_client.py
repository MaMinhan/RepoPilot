import asyncio
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import BaseModel

from app.services.run_events import emit
from app.core.config import get_settings


class EvidenceTimeout(TimeoutError):
    """A bounded evidence operation exceeded its deadline."""


class ToolCall(BaseModel):
    node: str
    tool: str
    arguments: dict[str, str | int]


class EvidenceClient:
    def __init__(self, session: ClientSession, repository_id: int | None):
        self.session = session
        self.repository_id = repository_id
        self.calls: list[ToolCall] = []

    async def call(self, node: str, tool: str, **kwargs):
        args = {**({"repository_id": self.repository_id} if self.repository_id is not None else {}), **kwargs}
        emit("tool", node=node, name=tool, arguments=args)
        try:
            async with asyncio.timeout(get_settings().mcp_tool_timeout):
                response = await self.session.call_tool(tool, args)
        except TimeoutError as exc:
            raise EvidenceTimeout("MCP 证据工具调用超时，请重试") from exc
        self.calls.append(ToolCall(node=node, tool=tool, arguments=args))
        if response.isError or response.structuredContent is None:
            raise RuntimeError(f"MCP tool {tool} failed in {node}")
        return response.structuredContent


@asynccontextmanager
async def open_evidence_client(repository_id: int | None):
    config = get_settings().model_dump(exclude_none=True, exclude={"github_token", "brave_search_api_key", "redis_url", "workbench_store"})
    params = StdioServerParameters(command=sys.executable, args=["-m", "app.mcp_server"],
                                   cwd=Path(__file__).resolve().parents[1],
                                   env={k.upper(): str(v) for k, v in config.items()})
    stack = AsyncExitStack()
    try:
        try:
            async with asyncio.timeout(get_settings().mcp_init_timeout):
                reader, writer = await stack.enter_async_context(stdio_client(params))
                session = await stack.enter_async_context(ClientSession(reader, writer))
                await session.initialize()
        except TimeoutError as exc:
            raise EvidenceTimeout("MCP 证据服务初始化超时，请重试") from exc
        yield EvidenceClient(session, repository_id)
    finally:
        await stack.aclose()


async def discover_web(query: str, site: str, version: str) -> dict:
    """Call the standalone, allowlisted web search MCP tool."""
    key = get_settings().brave_search_api_key
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.web_search_mcp"],
        cwd=Path(__file__).resolve().parents[1],
        env={"BRAVE_SEARCH_API_KEY": key or ""},
    )
    async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as session:
        async with asyncio.timeout(18):
            await session.initialize()
            response = await session.call_tool(
                "search_web", {"query": query, "site": site, "version": version},
            )
            if response.isError or not isinstance(response.structuredContent, dict):
                raise RuntimeError("Web search MCP call failed")
            return response.structuredContent
