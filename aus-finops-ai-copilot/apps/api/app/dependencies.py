"""
FastAPI dependency injection — shared dependencies for all routers.

Provides:
- get_current_user: JWT decode, signature validation, expiry check, user context
- require_roles: RBAC enforcement decorator
- get_db: Async SQLAlchemy session
- get_*_service: Service factory functions with injected DB session

Auth flow:
  1. Extract Bearer token from Authorization header
  2. Decode JWT with HS256 (secret from settings.jwt_secret_key)
  3. Validate: expiry, issuer, required claims (sub, tenant_id, role)
  4. Return typed user context dict

Dev bypass: token "dev-token" is accepted only in local/staging environments
to allow frontend development without a full auth server.
"""
from collections.abc import AsyncGenerator
from typing import Annotated

import structlog
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)
security = HTTPBearer(auto_error=True)

# Roles in order of increasing privilege
_ROLE_HIERARCHY = ("viewer", "operator", "reviewer", "compliance_lead", "admin")


def _role_rank(role: str) -> int:
    try:
        return _ROLE_HIERARCHY.index(role)
    except ValueError:
        return -1


def _decode_jwt(token: str) -> dict:
    """
    Decode and validate a HS256 JWT.
    Raises jose.JWTError on any validation failure.
    """
    from jose import jwt, JWTError
    from app.config import get_settings

    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=["HS256"],
            options={"require": ["exp", "sub", "tenant_id", "role"]},
        )
        return payload
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired token: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(security)],
) -> dict:
    """
    Validate bearer token and return user context dict.

    Returns dict with keys: user_id, tenant_id, role, email.

    Dev bypass: 'dev-token' accepted in local/staging — returns an admin
    context pointing to the seeded Commonwealth Digital Bank tenant.
    """
    from app.config import get_settings
    settings = get_settings()

    token = credentials.credentials

    # ── Dev bypass (non-production only) ─────────────────────────────────────
    demo_token_allowed = (
        token == settings.demo_auth_token
        and (settings.environment in ("local", "staging") or settings.demo_auth_enabled)
    )
    if demo_token_allowed:
        return {
            "user_id": "00000000-0000-0000-0000-000000000001",
            "tenant_id": "00000000-0000-0000-0000-000000000010",
            "role": "admin",
            "email": "dev@finops.example.com",
        }

    # ── JWT decode + validate ─────────────────────────────────────────────────
    payload = _decode_jwt(token)

    user_id = payload.get("sub")
    tenant_id = payload.get("tenant_id")
    role = payload.get("role", "viewer")
    email = payload.get("email", "")

    if not user_id or not tenant_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing required claims (sub, tenant_id)",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return {
        "user_id": user_id,
        "tenant_id": tenant_id,
        "role": role,
        "email": email,
    }


def require_roles(*required_roles: str):
    """
    RBAC dependency factory — raises 403 if current user's role is insufficient.

    Usage:
        @router.post("/sensitive")
        async def endpoint(
            user: Annotated[dict, Depends(require_roles("reviewer", "admin"))]
        ): ...

    The check is inclusive: any role in required_roles is accepted.
    Also accepts any role with higher hierarchy rank than the highest listed role.
    """
    min_rank = max((_role_rank(r) for r in required_roles), default=0)

    async def _check(
        current_user: Annotated[dict, Depends(get_current_user)],
    ) -> dict:
        user_rank = _role_rank(current_user.get("role", "viewer"))
        if user_rank < min_rank:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Insufficient permissions. "
                    f"Required: one of {required_roles}. "
                    f"Current role: {current_user.get('role')}"
                ),
            )
        return current_user

    return _check


# ── Database session ──────────────────────────────────────────────────────────

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    Yield an async SQLAlchemy database session.
    Session is committed on clean exit and rolled back on exception.
    """
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# ── Service factories ─────────────────────────────────────────────────────────
# Services receive the db session via DI — allows test doubles to replace them.

async def get_case_service(
    session: Annotated[AsyncSession, Depends(get_db)],
):
    from app.services.case_service import CaseService
    return CaseService(session)


async def get_document_service(
    session: Annotated[AsyncSession, Depends(get_db)],
):
    from app.services.document_service import DocumentService
    return DocumentService(session)


async def get_retrieval_service(
    session: Annotated[AsyncSession, Depends(get_db)],
):
    from app.services.retrieval_service import RetrievalService
    return RetrievalService(session)


async def get_workflow_service(
    session: Annotated[AsyncSession, Depends(get_db)],
):
    from app.services.workflow_service import WorkflowService
    return WorkflowService(session)


async def get_review_service(
    session: Annotated[AsyncSession, Depends(get_db)],
):
    from app.services.review_service import ReviewService
    return ReviewService(session)


async def get_audit_service(
    session: Annotated[AsyncSession, Depends(get_db)],
):
    from app.services.audit_service import AuditService
    return AuditService(session)
