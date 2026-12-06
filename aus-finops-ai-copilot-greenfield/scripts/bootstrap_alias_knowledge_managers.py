"""Provision two development-only Knowledge Managers for Alias four-eyes testing."""

# The script adds the repository root before importing application packages.
# ruff: noqa: E402

from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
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
from apps.api.app.models.security import (
    AuditLog,
    MembershipRoleAssignment,
    Tenant,
    TenantMembership,
    User,
    UserCredential,
)
from apps.api.app.security.types import HumanRole
from apps.api.app.services.account_authentication_service import PasswordHasherService

_ACCOUNTS = (
    ("km-alias-proposer@local.test", "Local Alias Knowledge Manager Proposer"),
    ("km-alias-approver@local.test", "Local Alias Knowledge Manager Approver"),
)


@dataclass(frozen=True, slots=True)
class LocalKnowledgeManager:
    email: str
    user_id: UUID
    membership_id: UUID


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：解析输入并生成结构化数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 argparse.Namespace；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create two development-only Knowledge Managers for Alias four-eyes testing."
    )
    parser.add_argument("--tenant-id", required=True, type=UUID)
    parser.add_argument(
        "--credentials-path",
        type=Path,
        default=ROOT / "artifacts" / "private" / "local_alias_knowledge_managers.json",
    )
    return parser.parse_args()


# 1. 输入：调用方传入的 settings、tenant_id、passwords。
# 2. 逻辑：创建评测、数据集或命令对象，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[LocalKnowledgeManager, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
async def create_alias_knowledge_managers(
    *, settings: Settings, tenant_id: UUID, passwords: dict[str, str]
) -> tuple[LocalKnowledgeManager, ...]:
    """Create the distinct human accounts and their audit events in one transaction."""
    if settings.environment.lower() != "development":
        raise RuntimeError("This command is allowed only when environment=development")
    if not settings.development_account_auth_enabled:
        raise RuntimeError("Enable DEVELOPMENT_ACCOUNT_AUTH_ENABLED before creating local accounts")
    if set(passwords) != {email for email, _ in _ACCOUNTS} or any(
        len(password) < 12 for password in passwords.values()
    ):
        raise ValueError("two distinct passwords of at least 12 characters are required")

    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session, session.begin():
            tenant = await session.get(Tenant, tenant_id)
            if tenant is None or tenant.status != "active":
                raise ValueError("requested active tenant does not exist")

            accounts: list[LocalKnowledgeManager] = []
            hasher = PasswordHasherService()
            for email, display_name in _ACCOUNTS:
                existing = await session.scalar(
                    select(User).where(User.normalized_email == email).with_for_update()
                )
                if existing is not None:
                    raise ValueError(f"local Alias Knowledge Manager already exists: {email}")
                user = User(normalized_email=email, display_name=display_name)
                session.add(user)
                await session.flush()
                membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id)
                session.add(membership)
                await session.flush()
                session.add(
                    MembershipRoleAssignment(
                        membership_id=membership.membership_id,
                        role=HumanRole.KNOWLEDGE_MANAGER.value,
                    )
                )
                session.add(
                    UserCredential(user_id=user.user_id, password_hash=hasher.hash(passwords[email]))
                )
                session.add(
                    AuditLog(
                        tenant_id=tenant.tenant_id,
                        actor_id=None,
                        actor_type="system",
                        actor_membership_id=None,
                        actor_roles=[],
                        action="bootstrap.alias_knowledge_manager_created",
                        object_type="user",
                        object_id=str(user.user_id),
                        data_classification="operational",
                        before_summary=None,
                        after_summary={"role": HumanRole.KNOWLEDGE_MANAGER.value},
                        metadata_json={"development_only": True, "purpose": "alias_four_eyes_testing"},
                    )
                )
                accounts.append(
                    LocalKnowledgeManager(
                        email=email,
                        user_id=user.user_id,
                        membership_id=membership.membership_id,
                    )
                )
            return tuple(accounts)
    finally:
        await engine.dispose()


# 1. 输入：调用方传入的 path、tenant_id、passwords。
# 2. 逻辑：写入受控的报告或输出文件，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _write_credentials(path: Path, *, tenant_id: UUID, passwords: dict[str, str]) -> None:
    if path.exists():
        raise FileExistsError(f"credentials file already exists: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    if temporary_path.exists():
        raise FileExistsError(f"temporary credentials file already exists: {temporary_path}")
    payload = {
        "development_only": True,
        "tenant_id": str(tenant_id),
        "accounts": [
            {"email": email, "password": passwords[email], "role": "knowledge_manager"}
            for email, _ in _ACCOUNTS
        ],
    }
    try:
        with temporary_path.open("x", encoding="utf-8") as output:
            json.dump(payload, output, ensure_ascii=False, indent=2)
            output.write("\n")
        os.chmod(temporary_path, 0o600)
        temporary_path.replace(path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：运行评测、验证或受控命令，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
async def run() -> None:
    args = parse_args()
    if args.credentials_path.exists():
        raise FileExistsError(f"credentials file already exists: {args.credentials_path}")
    passwords = {email: secrets.token_urlsafe(24) for email, _ in _ACCOUNTS}
    accounts = await create_alias_knowledge_managers(
        settings=Settings(), tenant_id=args.tenant_id, passwords=passwords
    )
    _write_credentials(args.credentials_path, tenant_id=args.tenant_id, passwords=passwords)
    print(
        json.dumps(
            {"accounts": [asdict(account) for account in accounts], "credentials_path": str(args.credentials_path)},
            default=str,
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(run())
