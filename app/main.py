from contextlib import asynccontextmanager
from pathlib import Path

from app.api.v1 import workbench

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1.router import router as api_v1_router
from app.core.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    @asynccontextmanager
    async def lifespan(app):
        workbench.initialize()
        yield

    application = FastAPI(
        lifespan=lifespan,
        title=settings.app_name,
        version="0.1.0",
        debug=settings.debug,
    )
    application.include_router(api_v1_router)
    application.include_router(workbench.router, prefix="/api/v1")

    ui = Path(__file__).parent / "ui"
    application.mount("/ui", StaticFiles(directory=ui), name="ui")

    @application.get("/", include_in_schema=False)
    async def dashboard():
        return FileResponse(ui / "index.html")

    @application.get("/health", tags=["system"])
    async def health_check() -> dict[str, str]:
        return {"status": "ok", "environment": settings.app_env}

    return application


app = create_app()
