# RepoPilot AI

RepoPilot AI is an evidence-grounded assistant for analyzing real GitHub Issues.

详细开发文档见 [docs/development.md](docs/development.md)。

## Day 1: run the API

If `uv` is installed:

```bash
uv sync --dev
uv run uvicorn app.main:app --reload
uv run pytest
```

Without `uv`, use a virtual environment and install the project dependencies from
`pyproject.toml` with your preferred Python package manager.

The API exposes:

- `GET /health`
- `GET /docs`

## Day 2: run PostgreSQL and migrations

```bash
docker compose up -d db
./.venv/bin/alembic upgrade head
./.venv/bin/python -m pytest
```

Stop the local database with:

```bash
docker compose down
```

## Day 3/4: ingest a real GitHub Issue

Set `GITHUB_TOKEN` in `.env` when using a personal access token. The client is
read-only and stores the Issue and comments locally.

```bash
./.venv/bin/python scripts/ingest_issue.py \
  https://github.com/encode/httpx/issues/123
```
