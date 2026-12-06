from collections.abc import Awaitable, Callable

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.config import Settings, get_settings
from apps.api.app.db.session import get_session
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authentication import AuthenticationError, decode_access_token
from apps.api.app.security.authorization import AuthorizationService, ResourceNotFound, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor, ResourceType
from apps.api.app.services.account_authentication_service import (
    AccountAuthenticationError,
    AccountAuthenticationService,
)

_bearer = HTTPBearer(auto_error=False)


async def get_current_actor(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> AuthorizedActor:
    development_session = request.headers.get("x-development-session")
    if development_session:
        try:
            authenticated = await AccountAuthenticationService(session, settings).authenticate_session(
                development_session
            )
            correlation_id = request.headers.get("x-correlation-id", "generated-at-boundary")
            actor = await AuthorizationService(SecurityRepository(session)).resolve_human_actor(
                user_id=authenticated.user_id,
                tenant_id=authenticated.tenant_id,
                correlation_id=correlation_id,
            )
            # Authentication performs read-only queries. Commit the implicit transaction
            # so domain services can own and commit their mutation transaction without
            # expiring objects held by a shared test session.
            await session.commit()
            return actor
        except (AccountAuthenticationError, AuthorizationDenied):
            await session.rollback()
            if credentials is None or credentials.scheme.lower() != "bearer":
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication_required"
                ) from None
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication_required"
        )
    try:
        user_id, tenant_id = decode_access_token(credentials.credentials, settings)
        correlation_id = request.headers.get("x-correlation-id", "generated-at-boundary")
        service = AuthorizationService(SecurityRepository(session))
        actor = await service.resolve_human_actor(
            user_id=user_id, tenant_id=tenant_id, correlation_id=correlation_id
        )
        await session.commit()
        return actor
    except AuthenticationError:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication_required"
        ) from None
    except AuthorizationDenied:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="access_denied") from None


def require_permission(
    permission: Permission,
    *,
    resource_type: ResourceType | None = None,
    resource_param: str | None = None,
) -> Callable[..., Awaitable[AuthorizedActor]]:
    async def dependency(
        request: Request,
        actor: AuthorizedActor = Depends(get_current_actor),
        session: AsyncSession = Depends(get_session),
    ) -> AuthorizedActor:
        resource = None
        if resource_type is not None and resource_param is not None:
            from uuid import UUID

            try:
                resource = ResourceRef(resource_type, UUID(request.path_params[resource_param]))
            except (KeyError, ValueError):
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="not_found"
                ) from None
        try:
            await AuthorizationService(SecurityRepository(session)).require(
                actor, permission, resource
            )
            await session.commit()
        except ResourceNotFound:
            await session.rollback()
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found") from None
        except AuthorizationDenied:
            await session.rollback()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="access_denied"
            ) from None
        return actor

    return dependency
