"""FastAPI dependencies for trusted identity and deterministic authorization."""

from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.security_repository import SecurityRepository
from app.security.authentication import AuthenticationError, authenticate_bearer_token
from app.security.authorization import (
    ActorResolutionError,
    AuthorizationService,
    PermissionDeniedError,
)
from app.security.permissions import Permission
from app.security.types import AuthorizedActor, ResourceType

if TYPE_CHECKING:
    from app.services.audit_service import AuditService
    from app.services.case_service import CaseService
    from app.services.document_service import DocumentService
    from app.services.retrieval_service import RetrievalService
    from app.services.review_service import ReviewService
    from app.services.workflow_service import WorkflowService

security = HTTPBearer(auto_error=True)


def _unauthenticated() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Yield one transaction-scoped database session for a request."""
    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_authorization_service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> AuthorizationService:
    return AuthorizationService(SecurityRepository(session))


async def get_current_actor(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(security)],
    authorization_service: Annotated[AuthorizationService, Depends(get_authorization_service)],
) -> AuthorizedActor:
    """Resolve an active human actor from verified token identity and PostgreSQL."""
    from app.config import get_settings

    try:
        identity = authenticate_bearer_token(credentials.credentials, get_settings())
        return await authorization_service.resolve_human_actor(
            user_id=identity.user_id,
            tenant_id=identity.tenant_id,
            correlation_id=getattr(request.state, "correlation_id", "missing-correlation-id"),
        )
    except (AuthenticationError, ActorResolutionError) as exc:
        raise _unauthenticated() from exc


def require_permission(
    permission: Permission,
    *,
    resource_type: ResourceType | None = None,
    resource_param: str | None = None,
) -> Callable[..., Awaitable[AuthorizedActor]]:
    """Create a request dependency that enforces one explicit permission."""

    async def check_permission(
        actor: Annotated[AuthorizedActor, Depends(get_current_actor)],
        authorization_service: Annotated[AuthorizationService, Depends(get_authorization_service)],
    ) -> AuthorizedActor:
        try:
            authorization_service.require(
                actor=actor,
                permission=permission,
                resource_type=resource_type,
                resource_id=None,
            )
        except PermissionDeniedError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission denied") from exc
        return actor

    return check_permission


async def get_case_service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> "CaseService":
    from app.services.case_service import CaseService

    return CaseService(session)


async def get_document_service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> "DocumentService":
    from app.services.document_service import DocumentService

    return DocumentService(session)


async def get_retrieval_service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> "RetrievalService":
    from app.services.retrieval_service import RetrievalService

    return RetrievalService(session)


async def get_workflow_service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> "WorkflowService":
    from app.services.workflow_service import WorkflowService

    return WorkflowService(session)


async def get_review_service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> "ReviewService":
    from app.services.review_service import ReviewService

    return ReviewService(session)


async def get_audit_service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> "AuditService":
    from app.services.audit_service import AuditService

    return AuditService(session)
