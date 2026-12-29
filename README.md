# RepoPilot AI

RepoPilot AI turns a GitHub Issue and its discussion into a diagnostic report with traceable evidence. Start in the browser workbench to review a report and its citations, or use the FastAPI endpoints to integrate issue ingestion and analysis into another tool.

- Ingest an issue and its comments through the read-only GitHub API and store them in PostgreSQL.
- Generate a structured report with an OpenAI-compatible model such as Qwen. Inspect the source passages and review proposed revisions in the workbench.
- Index issue text in Qdrant for retrieval. The analysis workflow can combine semantic and keyword search, use read-only MCP tools, and accept human review.

## Run locally

Use Python 3.11+, [uv](https://docs.astral.sh/uv/), and Docker Compose. Run these commands from the repository root.

```bash
cp .env.example .env
uv sync --dev
docker compose up -d --wait db qdrant
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

Open the [workbench](http://127.0.0.1:8000/) or the [interactive API reference](http://127.0.0.1:8000/docs). Use `curl http://127.0.0.1:8000/health` to check that the API responds.

| In `.env` | Used for |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection. The example matches the local Compose database. |
| `GITHUB_TOKEN` | Optional token for GitHub ingestion. Configure a token with access when working with private issues. |
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | Report generation and analysis. |
| `QDRANT_URL`, `EMBEDDING_*` | Vector indexing and retrieval. |
| `RERANK_*` | Optional model-based reranking. |

## Try an issue

Use the workbench with `https://github.com/encode/httpx/issues/3782`, or run the standalone ingestion command from the repository root.

```bash
uv run python scripts/ingest_issue.py https://github.com/encode/httpx/issues/3782
```

The CLI stores the issue and its comments locally. The workbench runs the analysis workflow when a model is configured. To inspect a saved result, see the [example report](docs/examples/httpx-3782-report.json) and its [verification output](docs/examples/httpx-3782-verification.json).

## Development

Run `uv run pytest tests/unit` for the unit tests. The full suite uses a separate `repilot-test` database. See the [development guide](docs/development.md) for test setup, API examples, indexing, and worker options. The [system assessment](docs/system-assessment.md) documents evaluation and known limitations.
