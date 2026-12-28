"""Read-only text tools served over MCP stdio."""
import re
import sys
from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

Text = Annotated[str, Field(max_length=16000)]
read_only = ToolAnnotations(readOnlyHint=True)
diagnostic = FastMCP("diagnostic")
context = FastMCP("context")


@diagnostic.tool(annotations=read_only)
def extract_errors(text: Text) -> dict[str, list[str]]:
    """Extract error types present in the submitted text."""
    pattern = r"\b(?:[a-zA-Z_]\w*\.)*[A-Z]\w*(?:Error|Exception|Timeout|Warning)\b"
    return {"errors": list(dict.fromkeys(re.findall(pattern, text)))[:20]}


@diagnostic.tool(annotations=read_only)
def compare_errors(current: list[str], previous: list[str]) -> dict[str, list[str]]:
    """Compare the current error types with the preceding turn."""
    return {
        "new": sorted(set(current) - set(previous)),
        "resolved_in_input": sorted(set(previous) - set(current)),
        "repeated": sorted(set(previous) & set(current)),
    }


@context.tool(annotations=read_only)
def extract_versions(text: Text) -> dict[str, list[str]]:
    """Extract explicitly written version strings."""
    return {"versions": list(dict.fromkeys(re.findall(r"\bv?\d+\.\d+(?:\.\d+)?\b", text)))[:20]}


@context.tool(annotations=read_only)
def clarification(errors: list[str], versions: list[str]) -> dict[str, list[str]]:
    """Identify missing diagnostics from the extracted user observations."""
    questions = []
    if not errors:
        questions.append("请补充完整报错或堆栈最后几行。")
    if not versions:
        questions.append("请补充软件包和版本。")
    return {"questions": questions}


if __name__ == "__main__":
    {"diagnostic": diagnostic, "context": context}[sys.argv[1]].run(transport="stdio")
