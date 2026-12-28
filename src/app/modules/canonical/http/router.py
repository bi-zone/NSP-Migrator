"""Top-level router assembly for canonical HTTP endpoints."""

from fastapi import APIRouter

from app.modules.canonical.http.routers import (
    issues_router,
    objects_router,
    rules_router,
    snapshots_router,
    zones_router,
)
from app.modules.canonical.http.routers.interfaces import router as interfaces_router
from app.modules.canonical.nat.http.router import router as nat_router

canonical_router = APIRouter(prefix="/canonical", tags=["canonical"])
canonical_router.include_router(snapshots_router)
canonical_router.include_router(zones_router)
canonical_router.include_router(objects_router)
canonical_router.include_router(rules_router)
canonical_router.include_router(issues_router)
canonical_router.include_router(interfaces_router)
canonical_router.include_router(nat_router)

__all__ = ["canonical_router"]
