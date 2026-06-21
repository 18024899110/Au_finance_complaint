"""
AUS FinOps AI Copilot — FastAPI application entry point.

Responsibilities:
- App factory with lifespan context (DB pool, Redis, LangSmith init)
- CORS and security middleware
- Router registration under /api/v1
- Structured logging bootstrap
- Global exception handlers
"""
import logging
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.middleware.correlation import CorrelationMiddleware
from app.middleware.security_headers import SecurityHeadersMiddleware
from app.routers import admin, cases, documents, health, retrieval, reviews, workflow

settings = get_settings()

# ── Structured logging ────────────────────────────────────────────────────────

structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.dev.ConsoleRenderer()
        if settings.environment == "local"
        else structlog.processors.JSONRenderer(),
    ],
    wrapper_class=structlog.make_filtering_bound_logger(
        logging.getLevelName(settings.log_level)
    ),
    context_class=dict,
    logger_factory=structlog.PrintLoggerFactory(),
)

logger = structlog.get_logger(__name__)


# ── Lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage startup / shutdown of shared resources."""
    logger.info(
        "Starting AUS FinOps AI Copilot API",
        version=settings.app_version,
        environment=settings.environment,
    )

    # LangSmith tracing (if enabled)
    if settings.langsmith_tracing_enabled and settings.langsmith_api_key:
        import os
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGCHAIN_API_KEY"] = settings.langsmith_api_key
        os.environ["LANGCHAIN_PROJECT"] = settings.langsmith_project
        logger.info("LangSmith tracing enabled", project=settings.langsmith_project)

    yield

    logger.info("Shutting down AUS FinOps AI Copilot API")


# ── Application factory ───────────────────────────────────────────────────────

def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Enterprise-grade AI complaint operations platform for Australian "
            "financial services. Provides complaint triage, evidence retrieval, "
            "grounded response drafting, citation verification, and human-review "
            "workflow orchestration."
        ),
        docs_url="/docs" if settings.environment != "production" else None,
        redoc_url="/redoc" if settings.environment != "production" else None,
        lifespan=lifespan,
    )

    # ── Security headers ──────────────────────────────────────────────────────
    app.add_middleware(SecurityHeadersMiddleware)

    # ── CORS ──────────────────────────────────────────────────────────────────
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Request correlation + logging ─────────────────────────────────────────
    app.add_middleware(CorrelationMiddleware)

    # ── Global exception handler ───────────────────────────────────────────────
    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.exception("Unhandled exception", error=str(exc), exc_info=True)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": "internal_server_error",
                "message": "An unexpected error occurred. The incident has been logged.",
            },
        )

    # ── Routers ───────────────────────────────────────────────────────────────
    prefix = settings.api_prefix
    app.include_router(health.router, tags=["Health"])
    app.include_router(cases.router, prefix=prefix, tags=["Cases"])
    app.include_router(documents.router, prefix=prefix, tags=["Documents"])
    app.include_router(retrieval.router, prefix=prefix, tags=["Retrieval"])
    app.include_router(workflow.router, prefix=prefix, tags=["Workflow"])
    app.include_router(reviews.router, prefix=prefix, tags=["Reviews"])
    app.include_router(admin.router, prefix=prefix, tags=["Admin"])

    return app


app = create_app()
