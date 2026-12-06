"""Create and initialize checkpoint tables with a separately privileged setup identity."""

from __future__ import annotations

import argparse
import asyncio
import os
from importlib import import_module
from re import fullmatch

from apps.worker.worker.runtime.checkpointer import (
    ApprovedCheckpointerDependency,
    PostgresCheckpointerConfig,
    PostgresCheckpointerFactory,
    require_approved_checkpointer,
)


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：解析输入并生成结构化数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 argparse.Namespace；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url-env", default="CHECKPOINTER_SETUP_DATABASE_URL")
    parser.add_argument("--schema", default="langgraph_checkpoint")
    parser.add_argument("--worker-role")
    parser.add_argument("--worker-password-env")
    parser.add_argument("--langgraph-version", required=True)
    parser.add_argument("--postgres-saver-version", required=True)
    return parser.parse_args()


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
async def main() -> int:
    args = parse_args()
    database_url = os.environ.get(args.database_url_env)
    if database_url is None:
        raise RuntimeError(f"{args.database_url_env} is required")
    dependency = ApprovedCheckpointerDependency(
        langgraph_version=args.langgraph_version,
        postgres_saver_version=args.postgres_saver_version,
    )
    require_approved_checkpointer(dependency)
    config = PostgresCheckpointerConfig(database_url=database_url, schema=args.schema)
    psycopg = import_module("psycopg")
    connection_type = psycopg.AsyncConnection
    async with await connection_type.connect(config.database_url) as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(f"CREATE SCHEMA IF NOT EXISTS {config.schema}")
        await connection.commit()
    factory = PostgresCheckpointerFactory(
        config=config,
        dependency=dependency,
    )
    async with factory.open() as saver:
        await saver.setup()  # type: ignore[attr-defined]
    if args.worker_role is not None:
        _validate_identifier(args.worker_role, "worker role")
        if args.worker_password_env is None:
            raise RuntimeError("--worker-password-env is required with --worker-role")
        worker_password = os.environ.get(args.worker_password_env)
        if worker_password is None or fullmatch(r"[0-9A-Fa-f]{32,}", worker_password) is None:
            raise RuntimeError("worker password must be a generated hexadecimal secret")
        database_name = _database_name(config.database_url)
        async with await connection_type.connect(config.database_url) as connection:
            async with connection.cursor() as cursor:
                await cursor.execute(
                    "SELECT 1 FROM pg_roles WHERE rolname = %s", (args.worker_role,)
                )
                if await cursor.fetchone() is None:
                    await cursor.execute(
                        f"CREATE ROLE {args.worker_role} LOGIN NOSUPERUSER NOCREATEDB "
                        f"NOCREATEROLE NOINHERIT PASSWORD '{worker_password}'"
                    )
                await cursor.execute(
                    f"GRANT CONNECT ON DATABASE {database_name} TO {args.worker_role}"
                )
                await cursor.execute(f"GRANT USAGE ON SCHEMA {args.schema} TO {args.worker_role}")
                await cursor.execute(
                    f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {args.schema} TO {args.worker_role}"
                )
                await cursor.execute(
                    f"GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA {args.schema} TO {args.worker_role}"
                )
            await connection.commit()
    print("Checkpoint schema setup completed")
    return 0


# 1. 输入：调用方传入的 value、label。
# 2. 逻辑：验证输入、报告或交付门禁，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _validate_identifier(value: str, label: str) -> None:
    if fullmatch(r"[a-z][a-z0-9_]*", value) is None:
        raise RuntimeError(f"{label} must be a lowercase PostgreSQL identifier")


# 1. 输入：调用方传入的 database_url。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _database_name(database_url: str) -> str:
    from urllib.parse import unquote, urlsplit

    value = unquote(urlsplit(database_url).path.lstrip("/"))
    _validate_identifier(value, "database name")
    return value


if __name__ == "__main__":
    if os.name == "nt":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            raise SystemExit(runner.run(main()))
    raise SystemExit(asyncio.run(main()))
