"""Create a development-only operator for the local login flow."""
# The script adds the repository root before importing application packages.
# ruff: noqa: E402

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from apps.api.app.config import Settings
from apps.api.app.models.security import (
    MembershipRoleAssignment,
    Tenant,
    TenantMembership,
    User,
)
from apps.api.app.security.authentication import issue_local_access_token
from apps.api.app.security.types import HumanRole


@dataclass(frozen=True, slots=True)
class LocalOperatorResult:
    tenant_id: UUID
    user_id: UUID
    membership_id: UUID
    role: str
    access_token: str | None = None


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：解析输入并生成结构化数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 argparse.Namespace；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create a development-only tenant operator for the local Web session bridge."
    )
    parser.add_argument("--display-name", default="Local Case Handler")
    parser.add_argument(
        "--role",
        choices=tuple(role.value for role in HumanRole),
        default=HumanRole.CASE_HANDLER.value,
    )
    parser.add_argument(
        "--tenant-id",
        type=UUID,
        help="Reuse an existing tenant instead of creating a new local tenant.",
    )
    parser.add_argument(
        "--issue-token",
        action="store_true",
        help="Print a legacy bridge token for POST /api/auth/local; development only.",
    )
    return parser.parse_args()


# 1. 输入：调用方传入的 settings、display_name、role、tenant_id、issue_token。
# 2. 逻辑：创建评测、数据集或命令对象，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 LocalOperatorResult；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
async def create_operator(
    *,
    settings: Settings,
    display_name: str,
    role: HumanRole,
    tenant_id: UUID | None,
    issue_token: bool,
) -> LocalOperatorResult:
    if settings.environment.lower() != "development":
        raise RuntimeError("This command is allowed only when environment=development")
    if not display_name.strip():
        raise ValueError("display name cannot be empty")

    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session, session.begin():
            tenant: Tenant
            if tenant_id is None:
                tenant = Tenant()
                session.add(tenant)
            else:
                existing_tenant = await session.get(Tenant, tenant_id)
                if existing_tenant is None:
                    raise ValueError("requested tenant does not exist")
                tenant = existing_tenant
            user = User(display_name=display_name.strip())
            session.add(user)
            await session.flush()
            membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id)
            session.add(membership)
            await session.flush()
            session.add(
                MembershipRoleAssignment(
                    membership_id=membership.membership_id,
                    role=role.value,
                )
            )
            await session.flush()
            result = LocalOperatorResult(
                tenant_id=tenant.tenant_id,
                user_id=user.user_id,
                membership_id=membership.membership_id,
                role=role.value,
                access_token=None,
            )
    finally:
        await engine.dispose()

    if issue_token:
        result = LocalOperatorResult(
            tenant_id=result.tenant_id,
            user_id=result.user_id,
            membership_id=result.membership_id,
            role=result.role,
            access_token=issue_local_access_token(
                user_id=result.user_id,
                tenant_id=result.tenant_id,
                settings=settings,
            ),
        )
    return result


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：运行评测、验证或受控命令，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
async def run() -> None:
    args = parse_args()
    settings = Settings()
    if args.issue_token and not settings.local_token_issuer_enabled:
        raise RuntimeError(
            "Set LOCAL_TOKEN_ISSUER_ENABLED=true in the development .env only for legacy bridge migration"
        )
    result = await create_operator(
        settings=settings,
        display_name=args.display_name,
        role=HumanRole(args.role),
        tenant_id=args.tenant_id,
        issue_token=args.issue_token,
    )
    print(json.dumps(asdict(result), default=str, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(run())
