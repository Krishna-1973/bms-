from fastapi import APIRouter

from . import (
    ai,
    analysis,
    bills,
    buildings,
    documents,
    events,
    findings,
    health,
    manuals,
    matrices,
    points,
    projects,
    reference,
    reports,
)

api_router = APIRouter(prefix="/api/v1")
# documents before manuals: /buildings/{id}/documents/dashboard must match before /buildings/{id}/documents/{document_id}
for module in (health, events, buildings, projects, matrices, points, bills, documents, manuals, analysis, findings, reports,
               reference, ai):
    api_router.include_router(module.router)
