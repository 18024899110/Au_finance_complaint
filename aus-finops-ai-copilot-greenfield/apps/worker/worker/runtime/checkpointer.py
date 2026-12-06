"""Fail-closed composition for the production PostgreSQL LangGraph Checkpointer."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from importlib import import_module
from importlib.metadata import PackageNotFoundError, version
from re import fullmatch
from typing import Protocol, cast
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit


class CheckpointerUnavailableError(RuntimeError):
    """The approved Checkpointer dependency is not safely available to this Worker."""


class AsyncPostgresSaverType(Protocol):
    # 1. 输入：调用方传入的 cls、conn_string。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 AsyncPostgresSaverType 所属的业务约束。
    # 3. 输出：返回签名约定的 AbstractAsyncContextManager[object]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    @classmethod
    def from_conn_string(cls, conn_string: str) -> AbstractAsyncContextManager[object]: ...


@dataclass(frozen=True, slots=True)
class ApprovedCheckpointerDependency:
    """Exact versions approved by the compatibility gate, not request input."""

    langgraph_version: str
    postgres_saver_version: str


@dataclass(frozen=True, slots=True)
class PostgresCheckpointerConfig:
    """Trusted Worker-only database configuration for checkpoint storage."""

    database_url: str
    schema: str = "langgraph_checkpoint"

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresCheckpointerConfig 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __post_init__(self) -> None:
        if not self.database_url.strip():
            raise ValueError("database_url is required")
        if fullmatch(r"[a-z][a-z0-9_]*", self.schema) is None:
            raise ValueError("schema must be a lowercase PostgreSQL identifier")


# 1. 输入：调用方传入的 config。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def checkpoint_connection_url(config: PostgresCheckpointerConfig) -> str:
    """Return a libpq URL whose server-side search path is checkpoint-only."""
    parts = urlsplit(config.database_url)
    if parts.scheme not in {"postgresql", "postgres"} or not parts.netloc:
        raise ValueError("a PostgreSQL libpq connection URL is required")
    query = parse_qsl(parts.query, keep_blank_values=True)
    if any(key == "options" for key, _ in query):
        raise ValueError("database URL must not override the checkpoint search_path")
    query.append(("options", f"-c search_path={config.schema}"))
    encoded_query = urlencode(query, quote_via=quote)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, encoded_query, parts.fragment))


class PostgresCheckpointerFactory:
    """Opens the official async saver only after an exact dependency check.

    The factory is intentionally not created from HTTP, task, or model input.  It does not call
    ``setup`` because schema/table creation belongs to the separately privileged setup command.
    """

    # 1. 输入：调用方传入的 self、config、dependency。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresCheckpointerFactory 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        config: PostgresCheckpointerConfig,
        dependency: ApprovedCheckpointerDependency,
    ) -> None:
        self._config = config
        self._dependency = dependency

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresCheckpointerFactory 所属的业务约束。
    # 3. 输出：返回签名约定的 AsyncIterator[object]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    @asynccontextmanager
    async def open(self) -> AsyncIterator[object]:
        saver_type = _require_official_saver(self._dependency)
        async with saver_type.from_conn_string(checkpoint_connection_url(self._config)) as saver:
            yield saver


# 1. 输入：调用方传入的 dependency。
# 2. 逻辑：拒绝不满足约束的请求，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AsyncPostgresSaverType；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _require_official_saver(dependency: ApprovedCheckpointerDependency) -> AsyncPostgresSaverType:
    _require_version("langgraph", dependency.langgraph_version)
    _require_version("langgraph-checkpoint-postgres", dependency.postgres_saver_version)
    try:
        module = import_module("langgraph.checkpoint.postgres.aio")
        saver_type = module.AsyncPostgresSaver
    except (ImportError, AttributeError) as error:
        raise CheckpointerUnavailableError(
            "The approved PostgreSQL Checkpointer cannot be imported; Agent execution stays closed"
        ) from error
    if not isinstance(saver_type, type):
        raise CheckpointerUnavailableError("AsyncPostgresSaver has an unsupported runtime shape")
    return cast(AsyncPostgresSaverType, saver_type)


# 1. 输入：调用方传入的 dependency。
# 2. 逻辑：拒绝不满足约束的请求，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def require_approved_checkpointer(dependency: ApprovedCheckpointerDependency) -> None:
    """Validate availability before a setup command attempts any database mutation."""
    _require_official_saver(dependency)


# 1. 输入：调用方传入的 package_name、expected_version。
# 2. 逻辑：拒绝不满足约束的请求，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _require_version(package_name: str, expected_version: str) -> None:
    try:
        installed_version = version(package_name)
    except PackageNotFoundError as error:
        raise CheckpointerUnavailableError(
            f"Required Checkpointer dependency {package_name!r} is not installed"
        ) from error
    if installed_version != expected_version:
        raise CheckpointerUnavailableError(
            f"Required Checkpointer dependency {package_name!r} is not at its approved version"
        )
