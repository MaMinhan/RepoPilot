"""Read-only web discovery, with fixed upstream endpoints and no page-fetch tool."""
import json
import os
import re
from collections import Counter
from html import unescape
from pathlib import PurePosixPath
from urllib.parse import quote
from typing import Annotated, Any

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from app.document_paths import rank_paths

server = FastMCP("RepoPilot web discovery")


@server.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def search_web(
    query: Annotated[str, Field(min_length=1, max_length=400)],
    site: Annotated[str, Field(pattern=r"^(docs\.python\.org|github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)$")],
    version: Annotated[str, Field(pattern=r"^\d+(?:\.\d+){1,2}$")],
) -> dict[str, Any]:
    """Discover candidate pages from the official Python index or Brave Search."""
    key = os.environ.get("BRAVE_SEARCH_API_KEY")
    async with httpx.AsyncClient(timeout=10) as client:
        if key:
            response = await client.get(
                "https://api.search.brave.com/res/v1/web/search",
                params={"q": f"site:{site} {query}", "count": 8},
                headers={"X-Subscription-Token": key, "Accept": "application/json"},
            )
            response.raise_for_status()
            return {"provider": "brave", "results": [
                {"title": row["title"], "url": row["url"]}
                for row in response.json().get("web", {}).get("results", [])[:8]
            ]}
        if site != "docs.python.org":
            repo = site.removeprefix("github.com/")
            for tag in (version, "v" + version):
                response = await client.get(f"https://api.github.com/repos/{repo}/git/trees/{tag}",
                                            params={"recursive": "1"})
                if response.status_code in {404, 422}:
                    continue
                response.raise_for_status()
                paths = [item["path"] for item in response.json()["tree"] if item["type"] == "blob"]
                return {"provider": "github-version-index", "results": [
                    {"title": PurePosixPath(path).stem,
                     "url": f"https://github.com/{repo}/blob/{tag}/{quote(path, safe='/')}"}
                    for path in rank_paths(paths, [query])[:8]
                ]}
            return {"provider": "github-version-index", "results": []}
        series = ".".join(version.split(".")[:2])
        root = f"https://docs.python.org/{series}/"
        response = await client.get(root + "searchindex.js")
        response.raise_for_status()
        index = json.loads(response.text.strip().removeprefix("Search.setIndex(").removesuffix(")"))
        scores: Counter[int] = Counter()
        words = set(re.findall(r"[a-z0-9_]+", query.lower()))
        for number, path in enumerate(index["docnames"]):
            if path.rsplit("/", 1)[-1].lower() in words:
                scores[number] += 12
        for namespace, objects in index.get("objects", {}).items():
            for number, _, _, _, name in objects:
                if name.lower() in words or f"{namespace}.{name}".lower() in query.lower():
                    scores[number] += 4
        for word in words:
            for field, weight in (("terms", 1), ("titleterms", 5)):
                matches = index.get(field, {}).get(word, [])
                for number in [matches] if isinstance(matches, int) else matches:
                    scores[number] += weight
        return {"provider": "python-docs", "results": [
            {"title": unescape(re.sub(r"<[^>]*>", "", index["titles"][number])),
             "url": root + index["docnames"][number] + ".html"}
            for number, _ in scores.most_common(8)
        ]}


if __name__ == "__main__":
    server.run(transport="stdio")
