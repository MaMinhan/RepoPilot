import asyncio

import pytest

from app.mcp_host import GRAPH, HostContext, sandbox_parameters


@pytest.mark.asyncio
async def test_parallel_extraction_joins_before_using_previous_turn():
    class Tools:
        def __init__(self):
            self.started = set()
            self.both_started = asyncio.Event()

        async def call(self, tool, **args):
            if tool.endswith(("extract_errors", "extract_versions")):
                self.started.add(tool)
                if len(self.started) == 2:
                    self.both_started.set()
                await asyncio.wait_for(self.both_started.wait(), timeout=1)
                return {"errors": ["ReadTimeout"]} if tool.endswith("extract_errors") else {"versions": []}
            if tool == "context.clarification":
                assert args == {"errors": ["ReadTimeout"], "versions": ["0.28.1"]}
                return {"questions": []}
            assert tool == "diagnostic.compare_errors"
            assert args == {"current": ["ReadTimeout"], "previous": ["PoolTimeout"]}
            return {"new": ["ReadTimeout"]}

    result = await GRAPH.ainvoke(
        {"text": "对比上一轮 ReadTimeout", "previous": {"errors": ["PoolTimeout"], "versions": ["0.28.1"]}},
        context=HostContext(Tools()),
    )
    assert result["comparison"] == {"new": ["ReadTimeout"]}


def test_sandbox_rejects_unregistered_server():
    with pytest.raises(ValueError, match="Unknown MCP server"):
        sandbox_parameters("unregistered", "example")
