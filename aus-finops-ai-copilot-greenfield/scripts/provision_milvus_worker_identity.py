"""Provision the development Milvus Worker identity with no ambient privileges."""

from __future__ import annotations

import argparse
import json
import os
import secrets
from pathlib import Path
from typing import Protocol

SERVICE_ACCOUNT = "svc_milvus_worker"
ROLE = "milvus_index_writer"
TOKEN_ENVIRONMENT_KEY = "MILVUS_WORKER_TOKEN"


class MilvusIdentityAdmin(Protocol):
    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 MilvusIdentityAdmin 所属的业务约束。
    # 3. 输出：返回签名约定的 list[str]；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def list_users(self) -> list[str]: ...

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 MilvusIdentityAdmin 所属的业务约束。
    # 3. 输出：返回签名约定的 list[str]；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def list_roles(self) -> list[str]: ...

    # 1. 输入：调用方传入的 self、user_name、password。
    # 2. 逻辑：创建评测、数据集或命令对象，并遵守 MilvusIdentityAdmin 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def create_user(self, *, user_name: str, password: str) -> None: ...

    # 1. 输入：调用方传入的 self、role_name。
    # 2. 逻辑：创建评测、数据集或命令对象，并遵守 MilvusIdentityAdmin 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def create_role(self, *, role_name: str) -> None: ...

    # 1. 输入：调用方传入的 self、user_name、role_name。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 MilvusIdentityAdmin 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def grant_role(self, *, user_name: str, role_name: str) -> None: ...


# 1. 输入：调用方传入的 client、password。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def provision_identity(*, client: MilvusIdentityAdmin, password: str) -> bool:
    """Create a worker identity and role without collection privileges.

    Granting Collection privileges is deferred until a specific, approved physical
    Collection exists. This prevents the service account from gaining a wildcard scope.
    """
    if len(password) < 32:
        raise ValueError("Milvus Worker password must contain at least 32 characters")
    users = set(client.list_users())
    roles = set(client.list_roles())
    created = False
    if SERVICE_ACCOUNT not in users:
        client.create_user(user_name=SERVICE_ACCOUNT, password=password)
        created = True
    if ROLE not in roles:
        client.create_role(role_name=ROLE)
        created = True
    if created:
        client.grant_role(user_name=SERVICE_ACCOUNT, role_name=ROLE)
    return created


# 1. 输入：调用方传入的 env_path、credentials_path、password。
# 2. 逻辑：写入受控的报告或输出文件，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _write_token(*, env_path: Path, credentials_path: Path, password: str) -> None:
    token = f"{SERVICE_ACCOUNT}:{password}"
    if credentials_path.exists():
        raise FileExistsError(f"credentials file already exists: {credentials_path}")
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    if any(line.startswith(f"{TOKEN_ENVIRONMENT_KEY}=") for line in lines):
        raise ValueError(f"{TOKEN_ENVIRONMENT_KEY} is already configured")
    credentials_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_credentials = credentials_path.with_suffix(credentials_path.suffix + ".tmp")
    temporary_env = env_path.with_suffix(env_path.suffix + ".milvus-worker.tmp")
    if temporary_credentials.exists() or temporary_env.exists():
        raise FileExistsError("a temporary provisioning file already exists")
    try:
        temporary_credentials.write_text(
            json.dumps(
                {
                    "development_only": True,
                    "service_account": SERVICE_ACCOUNT,
                    "role": ROLE,
                    "token": token,
                    "collection_privileges": [],
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        os.chmod(temporary_credentials, 0o600)
        temporary_env.write_text(
            "\n".join([*lines, f"{TOKEN_ENVIRONMENT_KEY}={token}"]) + "\n", encoding="utf-8"
        )
        temporary_credentials.replace(credentials_path)
        temporary_env.replace(env_path)
    finally:
        if temporary_credentials.exists():
            temporary_credentials.unlink()
        if temporary_env.exists():
            temporary_env.unlink()


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：解析输入并生成结构化数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 argparse.Namespace；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Provision the dedicated local Milvus Worker identity.")
    parser.add_argument("--env-path", type=Path, default=Path(".env"))
    parser.add_argument(
        "--credentials-path",
        type=Path,
        default=Path("artifacts/private/local_milvus_worker_identity.json"),
    )
    return parser.parse_args()


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：运行评测、验证或受控命令，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def run() -> None:
    args = parse_args()
    from pymilvus import MilvusClient  # type: ignore[import-untyped]

    root_password = os.environ.get("MILVUS_ROOT_PASSWORD")
    if not root_password:
        raise RuntimeError("MILVUS_ROOT_PASSWORD must be provided through the local environment")
    password = secrets.token_urlsafe(32)
    admin_uri = os.environ.get("MILVUS_ADMIN_URI", "http://127.0.0.1:19531")
    client = MilvusClient(uri=admin_uri, user="root", password=root_password)
    created = provision_identity(client=client, password=password)
    if not created:
        raise RuntimeError("Milvus Worker identity already exists; credentials were not changed")
    _write_token(env_path=args.env_path, credentials_path=args.credentials_path, password=password)
    print(
        json.dumps(
            {
                "service_account": SERVICE_ACCOUNT,
                "role": ROLE,
                "collection_privileges": [],
                "credentials_path": str(args.credentials_path),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    run()
