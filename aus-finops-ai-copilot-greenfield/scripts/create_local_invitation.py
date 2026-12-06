"""Create a development-only tenant invitation and print it once."""

# ruff: noqa: E402

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from uuid import UUID

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from apps.api.app.config import Settings
from apps.api.app.services.account_authentication_service import AccountAuthenticationService


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：解析输入并生成结构化数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 argparse.Namespace；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create a development-only tenant invitation.")
    parser.add_argument("--tenant-id", type=UUID, required=True)
    parser.add_argument("--created-by", type=UUID, required=True)
    return parser.parse_args()


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：运行评测、验证或受控命令，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
async def run() -> None:
    args = parse_args()
    settings = Settings()
    if settings.environment.lower() != "development":
        raise RuntimeError("This command is allowed only when environment=development")
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session, session.begin():
            code = await AccountAuthenticationService(session, settings).create_invitation(
                tenant_id=args.tenant_id,
                created_by=args.created_by,
            )
            print(json.dumps({"tenant_id": str(args.tenant_id), "invitation_code": code}, indent=2))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(run())
