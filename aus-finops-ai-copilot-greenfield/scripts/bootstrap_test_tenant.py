"""Create a development test tenant, Case Handler account, and authorized Case."""

# ruff: noqa: E402

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from apps.api.app.config import Settings
from apps.api.app.models.conversation import Case
from apps.api.app.models.security import (
    AuditLog,
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    Tenant,
    TenantMembership,
    User,
    UserCredential,
)
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import HumanRole, ResourceType
from apps.api.app.services.account_authentication_service import PasswordHasherService
from apps.api.app.services.conversation_service import ConversationService

_CASE_HANDLER_CASE_PERMISSIONS = (
    Permission.CASE_READ,
    Permission.CASE_UPDATE,
    Permission.CASE_RUN,
    Permission.ATTACHMENT_UPLOAD,
    Permission.ATTACHMENT_READ,
    Permission.ATTACHMENT_REPROCESS,
    Permission.EVIDENCE_READ,
    Permission.DRAFT_READ,
    Permission.DRAFT_EDIT,
    Permission.DRAFT_SUBMIT,
    Permission.DRAFT_COPY,
    Permission.DRAFT_EXPORT,
    Permission.EXPORT_READ,
)


@dataclass(frozen=True, slots=True)
class BootstrapResult:
    tenant_id: UUID
    user_id: UUID
    case_id: UUID
    email: str
    role: str
    reused_user: bool
    reused_case: bool


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：解析输入并生成结构化数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 argparse.Namespace；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create a development-only test tenant and authorized Case Handler Case."
    )
    parser.add_argument("--email", default="test-handler@local.test")
    parser.add_argument("--display-name", default="Local Test Case Handler")
    parser.add_argument("--password", required=True)
    parser.add_argument("--tenant-id", type=UUID)
    return parser.parse_args()


# 1. 输入：调用方传入的 settings、email、display_name、password、tenant_id。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 BootstrapResult；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
async def bootstrap_test_tenant(
    *, settings: Settings, email: str, display_name: str, password: str, tenant_id: UUID | None
) -> BootstrapResult:
    if settings.environment.lower() != "development":
        raise RuntimeError("This command is allowed only when environment=development")
    if not settings.development_account_auth_enabled:
        raise RuntimeError("Enable DEVELOPMENT_ACCOUNT_AUTH_ENABLED before creating a test account")
    normalized_email = email.strip().casefold()
    if "@" not in normalized_email or len(normalized_email) > 320:
        raise ValueError("email is invalid")
    if len(password) < 12:
        raise ValueError("password must contain at least 12 characters")
    if not display_name.strip():
        raise ValueError("display name cannot be empty")

    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            async with session.begin():
                user = await session.scalar(
                    select(User).where(User.normalized_email == normalized_email).with_for_update()
                )
                reused_user = user is not None
                if user is None:
                    tenant = await session.get(Tenant, tenant_id) if tenant_id else Tenant()
                    if tenant is None:
                        raise ValueError("requested tenant does not exist")
                    if tenant_id is None:
                        session.add(tenant)
                        await session.flush()
                    user = User(normalized_email=normalized_email, display_name=display_name.strip())
                    session.add(user)
                    await session.flush()
                    membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id)
                    session.add(membership)
                    await session.flush()
                    session.add(
                        MembershipRoleAssignment(
                            membership_id=membership.membership_id,
                            role=HumanRole.CASE_HANDLER.value,
                        )
                    )
                    session.add(
                        UserCredential(
                            user_id=user.user_id,
                            password_hash=PasswordHasherService().hash(password),
                        )
                    )
                    session.add(
                        AuditLog(
                            tenant_id=tenant.tenant_id,
                            actor_id=None,
                            actor_type="system",
                            actor_membership_id=None,
                            actor_roles=[],
                            action="bootstrap.test_case_handler_created",
                            object_type="user",
                            object_id=str(user.user_id),
                            after_summary={"role": HumanRole.CASE_HANDLER.value},
                            metadata_json={"development_only": True},
                        )
                    )
                    user_tenant_id = tenant.tenant_id
                    user_membership_id = membership.membership_id
                else:
                    membership = await session.scalar(
                        select(TenantMembership)
                        .where(
                            TenantMembership.user_id == user.user_id,
                            TenantMembership.status == "active",
                        )
                        .order_by(TenantMembership.created_at)
                    )
                    if membership is None:
                        raise ValueError("existing user has no active tenant membership")
                    user_tenant_id = membership.tenant_id
                    user_membership_id = membership.membership_id
                    if tenant_id is not None and tenant_id != user_tenant_id:
                        raise ValueError("existing user belongs to a different tenant")
                    role = await session.scalar(
                        select(MembershipRoleAssignment).where(
                            MembershipRoleAssignment.membership_id == membership.membership_id,
                            MembershipRoleAssignment.role == HumanRole.CASE_HANDLER.value,
                            MembershipRoleAssignment.status == "active",
                        )
                    )
                    if role is None:
                        session.add(
                            MembershipRoleAssignment(
                                membership_id=membership.membership_id,
                                role=HumanRole.CASE_HANDLER.value,
                            )
                        )

            user_id = user.user_id
            authorization = AuthorizationService(SecurityRepository(session))
            actor = await authorization.resolve_human_actor(
                user_id=user_id,
                tenant_id=user_tenant_id,
                correlation_id="bootstrap-test-tenant",
            )
            await session.rollback()

            case = await session.scalar(
                select(Case).where(Case.tenant_id == user_tenant_id).order_by(Case.created_at)
            )
            case_id = case.case_id if case is not None else None
            await session.rollback()
            reused_case = case is not None
            if case is None:
                case, _ = await ConversationService(
                    session=session,
                    authorization=authorization,
                    message_protector=None,
                ).create_case_with_primary_conversation(actor=actor)
                case_id = case.case_id
            assert case_id is not None

            async with session.begin():
                for permission in _CASE_HANDLER_CASE_PERMISSIONS:
                    existing_grant = await session.scalar(
                        select(ResourcePermissionGrant).where(
                            ResourcePermissionGrant.membership_id == user_membership_id,
                            ResourcePermissionGrant.resource_type == ResourceType.CASE.value,
                            ResourcePermissionGrant.resource_id == case_id,
                            ResourcePermissionGrant.permission == permission.value,
                            ResourcePermissionGrant.status == "active",
                        )
                    )
                    if existing_grant is None:
                        session.add(
                            ResourcePermissionGrant(
                                membership_id=user_membership_id,
                                resource_type=ResourceType.CASE.value,
                                resource_id=case_id,
                                permission=permission.value,
                            )
                        )
                if not reused_case:
                    session.add(
                        AuditLog(
                            tenant_id=user_tenant_id,
                            actor_id=actor.user_id,
                            actor_type="human",
                            actor_membership_id=actor.membership_id,
                            actor_roles=[HumanRole.CASE_HANDLER.value],
                            action="bootstrap.test_case_created",
                            object_type="case",
                            object_id=str(case_id),
                            after_summary={"authorized_role": HumanRole.CASE_HANDLER.value},
                            metadata_json={"development_only": True},
                        )
                    )
            return BootstrapResult(
                tenant_id=user_tenant_id,
                user_id=user_id,
                case_id=case_id,
                email=normalized_email,
                role=HumanRole.CASE_HANDLER.value,
                reused_user=reused_user,
                reused_case=reused_case,
            )
    finally:
        await engine.dispose()


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：运行评测、验证或受控命令，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
async def run() -> None:
    args = parse_args()
    result = await bootstrap_test_tenant(
        settings=Settings(),
        email=args.email,
        display_name=args.display_name,
        password=args.password,
        tenant_id=args.tenant_id,
    )
    print(json.dumps(asdict(result), default=str, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(run())
