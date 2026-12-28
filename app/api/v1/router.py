from fastapi import APIRouter

from app.api.v1.document_review import router as document_review_router
from app.api.v1.knowledge import router as knowledge_router
from app.api.v1.mcp_host import router as mcp_host_router
from app.api.v1.search import router as search_router
from app.api.v1.tasks import router as tasks_router


router = APIRouter(prefix="/api/v1")
router.include_router(tasks_router)
router.include_router(search_router)
router.include_router(knowledge_router)
router.include_router(document_review_router)
router.include_router(mcp_host_router)
