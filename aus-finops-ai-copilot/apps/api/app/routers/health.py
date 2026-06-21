"""
Health check and operational metrics endpoints.

/health    — liveness probe (always returns 200 if process is alive)
/readiness — readiness probe (checks DB + Redis; 503 if degraded)
/metrics   — operational KPIs for the Copilot platform (case volumes, queue depths, etc.)
"""
from datetime import datetime, timezone

from fastapi import APIRouter
from pydantic import BaseModel

from app.config import get_settings

router = APIRouter()
settings = get_settings()


# ── Response schemas ──────────────────────────────────────────────────────────

class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    environment: str
    timestamp: str


class ReadinessResponse(HealthResponse):
    checks: dict[str, str]


class MetricsResponse(BaseModel):
    timestamp: str
    cases: dict[str, int]
    workflows: dict[str, int]
    review_queue: dict[str, int]
    documents: dict[str, int]
    langsmith: dict[str, str]


# ── Liveness ──────────────────────────────────────────────────────────────────

@router.get("/health", response_model=HealthResponse, summary="Liveness probe")
async def health_check() -> HealthResponse:
    """Returns 200 if the process is alive."""
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


# ── Readiness ─────────────────────────────────────────────────────────────────

@router.get("/readiness", response_model=ReadinessResponse, summary="Readiness probe")
async def readiness_check() -> ReadinessResponse:
    """
    Returns 200 when the service is ready to accept traffic.
    Checks connectivity to PostgreSQL and Redis.
    Returns 503 if any critical dependency is unavailable.
    """
    from fastapi import status
    from fastapi.responses import JSONResponse

    checks: dict[str, str] = {}
    overall_ok = True

    # PostgreSQL check
    try:
        from app.db.session import check_db_connection
        await check_db_connection()
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = f"error: {type(exc).__name__}"
        overall_ok = False

    # Redis check (gracefully degrade if redis client not configured)
    try:
        import os
        import ssl
        from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

        import redis.asyncio as aioredis

        redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
        redis_kwargs = {"socket_connect_timeout": 2}
        if redis_url.startswith("rediss://"):
            parts = urlsplit(redis_url)
            query = dict(parse_qsl(parts.query))
            cert_reqs = query.pop("ssl_cert_reqs", None)
            if cert_reqs:
                redis_kwargs["ssl_cert_reqs"] = getattr(
                    ssl, cert_reqs, ssl.CERT_REQUIRED
                )
                redis_url = urlunsplit(
                    (
                        parts.scheme,
                        parts.netloc,
                        parts.path,
                        urlencode(query),
                        parts.fragment,
                    )
                )
        client = aioredis.from_url(redis_url, **redis_kwargs)
        await client.ping()
        await client.aclose()
        checks["redis"] = "ok"
    except ImportError:
        checks["redis"] = "not_configured"
    except Exception as exc:
        checks["redis"] = f"error: {type(exc).__name__}"
        # Redis degradation is non-fatal (affects Celery queue only)

    body = ReadinessResponse(
        status="ok" if overall_ok else "degraded",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        timestamp=datetime.now(timezone.utc).isoformat(),
        checks=checks,
    )

    if not overall_ok:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=body.model_dump(),
        )
    return body


# ── Metrics ───────────────────────────────────────────────────────────────────

@router.get("/metrics", response_model=MetricsResponse, summary="Operational metrics")
async def metrics() -> MetricsResponse:
    """
    Returns operational KPIs for the Copilot platform.

    Queries are tenant-agnostic (admin-level view). In production this
    endpoint should be protected by network policy or an admin API key.

    Metrics include:
    - Case volumes by status
    - Active and queued workflow runs
    - Review queue depth (pending + high-risk)
    - Document ingestion queue
    - LangSmith tracing status
    """
    from sqlalchemy import text, func, select
    from app.db.session import AsyncSessionLocal
    from app.models.case import Case
    from app.models.workflow import WorkflowRun
    from app.models.review import ReviewTask
    from app.models.document import Document

    case_counts: dict[str, int] = {}
    workflow_counts: dict[str, int] = {}
    review_counts: dict[str, int] = {}
    doc_counts: dict[str, int] = {}

    try:
        async with AsyncSessionLocal() as session:
            # Case counts by status
            rows = await session.execute(
                select(Case.status, func.count(Case.case_id))
                .group_by(Case.status)
            )
            for status_val, cnt in rows:
                case_counts[status_val] = cnt
            case_counts["total"] = sum(case_counts.values())

            # Workflow run counts by status (last 7 days)
            wf_rows = await session.execute(
                select(WorkflowRun.status, func.count(WorkflowRun.run_id))
                .where(
                    WorkflowRun.created_at >= text("now() - interval '7 days'")
                )
                .group_by(WorkflowRun.status)
            )
            for status_val, cnt in wf_rows:
                workflow_counts[status_val] = cnt

            # Average workflow latency (last 24h, completed runs only)
            latency_row = await session.execute(
                select(
                    func.avg(
                        func.extract("epoch", WorkflowRun.completed_at)
                        - func.extract("epoch", WorkflowRun.started_at)
                    )
                )
                .where(
                    WorkflowRun.status == "completed",
                    WorkflowRun.completed_at >= text("now() - interval '24 hours'"),
                    WorkflowRun.started_at.isnot(None),
                    WorkflowRun.completed_at.isnot(None),
                )
            )
            avg_latency = latency_row.scalar()
            workflow_counts["avg_latency_seconds_24h"] = (
                int(avg_latency) if avg_latency else 0
            )

            # Review queue depth
            rq_total = await session.execute(
                select(func.count(ReviewTask.task_id))
                .where(ReviewTask.status == "pending")
            )
            review_counts["pending"] = rq_total.scalar() or 0

            high_risk_flags = ["vulnerable_customer", "hardship"]
            rq_high = await session.execute(
                select(func.count(ReviewTask.task_id))
                .where(
                    ReviewTask.status == "pending",
                    ReviewTask.risk_flags.overlap(high_risk_flags),  # type: ignore[attr-defined]
                )
            )
            review_counts["high_risk_pending"] = rq_high.scalar() or 0

            # Document ingestion queue
            for doc_status in ("pending", "processing", "indexed", "failed"):
                cnt_row = await session.execute(
                    select(func.count(Document.document_id))
                    .where(Document.ingestion_status == doc_status)
                )
                doc_counts[doc_status] = cnt_row.scalar() or 0

    except Exception as exc:
        # Metrics endpoint must not crash the platform
        case_counts["error"] = str(exc)[:100]

    # LangSmith status
    import os
    langsmith_info: dict[str, str] = {
        "tracing_enabled": str(settings.langsmith_tracing_enabled).lower(),
        "project": settings.langsmith_project if settings.langsmith_tracing_enabled else "disabled",
    }

    return MetricsResponse(
        timestamp=datetime.now(timezone.utc).isoformat(),
        cases=case_counts,
        workflows=workflow_counts,
        review_queue=review_counts,
        documents=doc_counts,
        langsmith=langsmith_info,
    )
