"""Create the first development System Administrator without printing credentials."""

# ruff: noqa: E402

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import sys
from pathlib import Path
from uuid import UUID

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from apps.api.app.config import Settings
from apps.api.app.models.security import (
    AuditLog,
    MembershipRoleAssignment,
    Tenant,
    TenantMembership,
    User,
    UserCredential,
)
from apps.api.app.services.account_authentication_service import PasswordHasherService


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：解析输入并生成结构化数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 argparse.Namespace；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create the first development System Administrator.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--display-name", default="Local System Administrator")
    parser.add_argument("--tenant-id", type=UUID)
    parser.add_argument("--password")
    return parser.parse_args()


# 1. 输入：调用方传入的 settings、email、display_name、password、tenant_id。
# 2. 逻辑：创建评测、数据集或命令对象，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, str]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
async def create_admin(
    *, settings: Settings, email: str, display_name: str, password: str, tenant_id: UUID | None
) -> dict[str, str]:
    if settings.environment.lower() != "development":
        raise RuntimeError("This command is allowed only when environment=development")
    if not settings.development_account_auth_enabled:
        raise RuntimeError("Enable DEVELOPMENT_ACCOUNT_AUTH_ENABLED before creating a local account")
    if not email.strip() or not display_name.strip():
        raise ValueError("email and display name are required")

    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session, session.begin():
            tenant = await session.get(Tenant, tenant_id) if tenant_id else Tenant()
            if tenant is None:
                raise ValueError("requested tenant does not exist")
            if tenant_id is None:
                session.add(tenant)
                await session.flush()
            user = User(normalized_email=email.strip().casefold(), display_name=display_name.strip())
            session.add(user)
            await session.flush()
            membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id)
            session.add(membership)
            await session.flush()
            session.add(
                MembershipRoleAssignment(
                    membership_id=membership.membership_id,
                    role="system_administrator",
                )
            )
            session.add(UserCredential(user_id=user.user_id, password_hash=PasswordHasherService().hash(password)))
            session.add(
                AuditLog(
                    tenant_id=tenant.tenant_id,
                    actor_id=None,
                    actor_type="system",
                    actor_membership_id=None,
                    actor_roles=[],
                    action="bootstrap.system_administrator_created",
                    object_type="user",
                    object_id=str(user.user_id),
                    data_classification="operational",
                    before_summary=None,
                    after_summary={"role": "system_administrator"},
                    metadata_json={"bootstrap": True},
                )
            )
            await session.flush()
            return {
                "tenant_id": str(tenant.tenant_id),
                "user_id": str(user.user_id),
                "membership_id": str(membership.membership_id),
                "role": "system_administrator",
            }
    finally:
        await engine.dispose()


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：运行评测、验证或受控命令，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
async def run() -> None:
    args = parse_args()
    password = args.password or getpass.getpass("Development account password: ")
    result = await create_admin(
        settings=Settings(),
        email=args.email,
        display_name=args.display_name,
        password=password,
        tenant_id=args.tenant_id,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(run())
