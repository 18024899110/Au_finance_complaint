from fastapi import FastAPI

from apps.api.app.routers.attachments import router as attachments_router
from apps.api.app.routers.audit import router as audit_router
from apps.api.app.routers.authentication import router as authentication_router
from apps.api.app.routers.cases import router as cases_router
from apps.api.app.routers.compliance import router as compliance_router
from apps.api.app.routers.conversations import router as conversations_router
from apps.api.app.routers.drafts import router as drafts_router
from apps.api.app.routers.evidence import router as evidence_router
from apps.api.app.routers.exports import router as exports_router
from apps.api.app.routers.historical_experiences import router as historical_experiences_router
from apps.api.app.routers.official_sources import router as official_sources_router
from apps.api.app.routers.policies import router as policies_router
from apps.api.app.routers.retrieval import router as retrieval_router
from apps.api.app.routers.review_tasks import router as review_tasks_router
from apps.api.app.routers.runs import router as runs_router
from apps.api.app.routers.session import router as session_router
from apps.api.app.routers.tenant_experience_configuration import (
    router as tenant_experience_configuration_router,
)

app = FastAPI(title="AUS FinOps AI Copilot")
app.include_router(attachments_router)
app.include_router(authentication_router)
app.include_router(audit_router)
app.include_router(cases_router)
app.include_router(conversations_router)
app.include_router(compliance_router)
app.include_router(drafts_router)
app.include_router(evidence_router)
app.include_router(exports_router)
app.include_router(historical_experiences_router)
app.include_router(official_sources_router)
app.include_router(policies_router)
app.include_router(retrieval_router)
app.include_router(runs_router)
app.include_router(review_tasks_router)
app.include_router(session_router)
app.include_router(tenant_experience_configuration_router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}
