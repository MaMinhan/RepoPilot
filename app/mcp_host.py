"""Aggregate approved MCP tools and run only the Host's fixed workflow routes."""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from typing_extensions import TypedDict

TOOLS = {
    "diagnostic": frozenset({"extract_errors", "compare_errors"}),
    "context": frozenset({"extract_versions", "clarification"}),
}
IMAGE = "repopilot-mcp-sandbox:local"
CAPACITY = asyncio.Semaphore(4)


def sandbox_parameters(server: str, name: str) -> StdioServerParameters:
    if server not in TOOLS:
        raise ValueError("Unknown MCP server")
    return StdioServerParameters(command="docker", args=[
        "run", "--rm", "-i", "--pull=never", "--name", name,
        "--network=none", "--read-only", "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true", "--user=65534:65534",
        "--memory=192m", "--cpus=0.5", "--pids-limit=32",
        "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=8m", IMAGE, server,
    ])


async def remove_container(name: str) -> None:
    process = await asyncio.create_subprocess_exec(
        "docker", "rm", "-f", name,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        await asyncio.wait_for(process.wait(), timeout=5)
    except TimeoutError:
        process.kill()
        await process.wait()


class ToolPool:
    def __init__(self):
        self.routes: dict[str, tuple[ClientSession, str]] = {}
        self.calls: list[dict] = []

    async def register(self, server: str, session: ClientSession) -> None:
        tools = (await session.list_tools()).tools
        allowed = TOOLS[server]
        discovered = {tool.name for tool in tools
                      if tool.name in allowed and tool.annotations and tool.annotations.readOnlyHint}
        if discovered != allowed:
            raise RuntimeError(f"Unexpected tool manifest for {server}")
        self.routes.update({f"{server}.{name}": (session, name) for name in discovered})

    async def call(self, tool: str, **arguments) -> dict:
        session, name = self.routes[tool]
        async with asyncio.timeout(10):
            response = await session.call_tool(name, arguments)
        if response.isError or not isinstance(response.structuredContent, dict):
            raise RuntimeError(f"MCP tool failed: {tool}")
        self.calls.append({"tool": tool, "arguments": arguments, "result": response.structuredContent})
        return response.structuredContent


@asynccontextmanager
async def open_tool_pool():
    containers = []
    async with CAPACITY:
        try:
            async with AsyncExitStack() as stack:
                pool = ToolPool()
                for server in TOOLS:
                    name = f"repopilot-mcp-{uuid4().hex}"
                    containers.append(name)
                    reader, writer = await stack.enter_async_context(
                        stdio_client(sandbox_parameters(server, name))
                    )
                    session = await stack.enter_async_context(ClientSession(reader, writer))
                    # Scope the timeout to requests, outside stdio context initialization.
                    async with asyncio.timeout(15):
                        await session.initialize()
                        await pool.register(server, session)
                yield pool
        finally:
            await asyncio.gather(*(remove_container(name) for name in containers))


class State(TypedDict, total=False):
    text: str
    previous: dict
    intent: str
    errors: list[str]
    versions: list[str]
    questions: list[str]
    comparison: dict


@dataclass
class HostContext:
    tools: ToolPool


def identify_intent(state: State):
    text = state["text"].strip()
    is_comparison = text.startswith(("对比", "比较")) or text.casefold().startswith("compare ")
    return {"intent": "compare" if is_comparison else "diagnose"}


async def detect_errors(state: State, runtime: Runtime[HostContext]):
    return await runtime.context.tools.call("diagnostic.extract_errors", text=state["text"])


async def detect_versions(state: State, runtime: Runtime[HostContext]):
    return await runtime.context.tools.call("context.extract_versions", text=state["text"])


async def check_context(state: State, runtime: Runtime[HostContext]):
    versions = state["versions"] or state["previous"].get("versions", [])
    errors = state["errors"]
    if state["intent"] == "diagnose" and not errors:
        errors = state["previous"].get("errors", [])
    result = await runtime.context.tools.call("context.clarification", errors=errors, versions=versions)
    return {**result, "errors": errors, "versions": versions}


def after_context(state: State):
    if state["questions"] or state["intent"] != "compare":
        return END
    return "compare"


async def compare(state: State, runtime: Runtime[HostContext]):
    previous = state["previous"].get("errors", [])
    if not previous:
        return {"questions": ["请先提交一轮报错，作为比较基线。"]}
    result = await runtime.context.tools.call(
        "diagnostic.compare_errors", current=state["errors"], previous=previous,
    )
    return {"comparison": result}


def build_graph():
    graph = StateGraph(State, context_schema=HostContext)
    graph.add_node(identify_intent)
    graph.add_node(detect_errors)
    graph.add_node(detect_versions)
    graph.add_node(check_context)
    graph.add_node(compare)
    graph.add_edge(START, "identify_intent")
    graph.add_edge("identify_intent", "detect_errors")
    graph.add_edge("identify_intent", "detect_versions")
    graph.add_edge(["detect_errors", "detect_versions"], "check_context")
    graph.add_conditional_edges("check_context", after_context, {"compare": "compare", END: END})
    graph.add_edge("compare", END)
    return graph.compile()


GRAPH = build_graph()


async def run_turn(text: str, previous: dict):
    async with open_tool_pool() as pool:
        output = await GRAPH.ainvoke({"text": text, "previous": previous}, context=HostContext(pool))
        return {
            "intent": output["intent"], "errors": output["errors"], "versions": output["versions"],
            "questions": output["questions"], "comparison": output.get("comparison"),
            "tools": sorted(pool.routes), "tool_calls": pool.calls,
        }
