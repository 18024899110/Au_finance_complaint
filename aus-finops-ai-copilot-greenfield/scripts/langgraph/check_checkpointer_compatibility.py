"""Run the PostgreSQL Checkpointer compatibility gate without recording credentials."""

# mypy: ignore-errors

from __future__ import annotations

import argparse
import asyncio
import json
import os
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from hashlib import sha256
from importlib import import_module
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from re import fullmatch
from typing import Any
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
CANDIDATES_PATH = Path(__file__).with_name("checkpointer_candidates.json")
REPORT_DIRECTORY = ROOT / "artifacts" / "evaluations" / "checkpointer-compatibility"


@dataclass(frozen=True, slots=True)
class CompatibilityCheck:
    name: str
    passed: bool
    detail: str


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：解析输入并生成结构化数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 argparse.Namespace；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate", default="all")
    parser.add_argument("--database-url-env", default="CHECKPOINTER_COMPAT_DATABASE_URL")
    parser.add_argument("--write-report", action="store_true")
    return parser.parse_args()


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：加载受控数据集、配置或状态，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 list[dict[str, Any]]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def load_candidates() -> list[dict[str, Any]]:
    data = json.loads(CANDIDATES_PATH.read_text(encoding="utf-8"))
    return list(data["candidates"])


# 1. 输入：调用方传入的 candidate_id。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 list[dict[str, Any]]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def select_candidates(candidate_id: str) -> list[dict[str, Any]]:
    candidates = load_candidates()
    selected = (
        candidates
        if candidate_id == "all"
        else [item for item in candidates if item["id"] == candidate_id]
    )
    if not selected:
        raise ValueError(f"Unknown Checkpointer candidate: {candidate_id}")
    return selected


# 1. 输入：调用方传入的 candidate。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 list[CompatibilityCheck]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def package_checks(candidate: dict[str, Any]) -> list[CompatibilityCheck]:
    checks: list[CompatibilityCheck] = []
    for package_name, expected_version in candidate["packages"].items():
        try:
            installed = version(package_name)
        except PackageNotFoundError:
            checks.append(CompatibilityCheck(f"package:{package_name}", False, "not installed"))
        else:
            checks.append(
                CompatibilityCheck(
                    f"package:{package_name}",
                    installed == expected_version,
                    "installed exact version"
                    if installed == expected_version
                    else "unexpected version",
                )
            )
    try:
        import_module("langgraph.checkpoint.postgres.aio")
    except ImportError as error:
        checks.append(
            CompatibilityCheck("official_async_saver_import", False, type(error).__name__)
        )
    else:
        checks.append(
            CompatibilityCheck("official_async_saver_import", True, "AsyncPostgresSaver importable")
        )
    return checks


# 1. 输入：调用方传入的 database_url、schema。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def checkpoint_url(database_url: str, schema: str) -> str:
    parts = urlsplit(database_url)
    if parts.scheme not in {"postgresql", "postgres"} or not parts.netloc:
        raise ValueError("CHECKPOINTER_COMPAT_DATABASE_URL must be a PostgreSQL libpq URL")
    query = parse_qsl(parts.query, keep_blank_values=True)
    if any(key == "options" for key, _ in query):
        raise ValueError("database URL may not set libpq options")
    query.append(("options", f"-c search_path={schema}"))
    encoded_query = urlencode(query, quote_via=quote)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, encoded_query, parts.fragment))


# 1. 输入：调用方传入的 database_url、username、password。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def replace_credentials(database_url: str, *, username: str, password: str) -> str:
    """Build an ephemeral Worker URL without putting credentials in reports or logs."""
    parts = urlsplit(database_url)
    if parts.hostname is None:
        raise ValueError("database URL must include a hostname")
    host = parts.hostname
    if ":" in host:
        host = f"[{host}]"
    netloc = f"{quote(username, safe='')}:{quote(password, safe='')}@{host}"
    if parts.port is not None:
        netloc = f"{netloc}:{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


# 1. 输入：调用方传入的 database_url。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 list[CompatibilityCheck]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
async def database_checks(database_url: str) -> list[CompatibilityCheck]:
    """Exercise persistence and prove whether the supplied identity is least-privilege safe."""
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from langgraph.graph import END, START, StateGraph
    from psycopg import AsyncConnection
    from typing_extensions import TypedDict

    schema = f"checkpoint_compat_{uuid4().hex}"
    worker_role = f"checkpoint_worker_{uuid4().hex}"
    worker_password = uuid4().hex
    worker_url = replace_credentials(
        database_url,
        username=worker_role,
        password=worker_password,
    )
    database_name = unquote(urlsplit(database_url).path.lstrip("/"))
    if fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", database_name) is None:
        raise ValueError("database URL must name a portable PostgreSQL database")
    checks: list[CompatibilityCheck] = []
    calls = {"first": 0, "second": 0}

    class State(TypedDict):
        completed: list[str]

    # 1. 输入：调用方传入的 state。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
    # 3. 输出：返回签名约定的 dict[str, list[str]]；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    async def first(state: State) -> dict[str, list[str]]:
        calls["first"] += 1
        return {"completed": [*state["completed"], "first"]}

    # 1. 输入：调用方传入的 state。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
    # 3. 输出：返回签名约定的 dict[str, list[str]]；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    async def second(state: State) -> dict[str, list[str]]:
        calls["second"] += 1
        return {"completed": [*state["completed"], "second"]}

    try:
        async with await AsyncConnection.connect(database_url) as setup_connection:
            async with setup_connection.cursor() as cursor:
                await cursor.execute(f"CREATE SCHEMA {schema}")
            await setup_connection.commit()
        async with AsyncPostgresSaver.from_conn_string(
            checkpoint_url(database_url, schema)
        ) as saver:
            await saver.setup()
            await saver.setup()
        async with await AsyncConnection.connect(database_url) as setup_connection:
            async with setup_connection.cursor() as cursor:
                await cursor.execute(
                    f"CREATE ROLE {worker_role} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT "
                    f"PASSWORD '{worker_password}'"
                )
                await cursor.execute(f"GRANT CONNECT ON DATABASE {database_name} TO {worker_role}")
                await cursor.execute(f"GRANT USAGE ON SCHEMA {schema} TO {worker_role}")
                await cursor.execute(
                    f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {schema} TO {worker_role}"
                )
                await cursor.execute(
                    f"GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA {schema} TO {worker_role}"
                )
            await setup_connection.commit()
        builder = StateGraph(State)
        builder.add_node("first", first)
        builder.add_node("second", second)
        builder.add_edge(START, "first")
        builder.add_edge("first", "second")
        builder.add_edge("second", END)
        async with AsyncPostgresSaver.from_conn_string(checkpoint_url(worker_url, schema)) as saver:
            graph = builder.compile(checkpointer=saver, interrupt_after=["first"])
            run_a = {"configurable": {"thread_id": "compatibility-run-a"}}
            run_b = {"configurable": {"thread_id": "compatibility-run-b"}}
            paused = await graph.ainvoke({"completed": []}, run_a, durability="sync")
            assert paused["completed"] == ["first"]
            assert calls == {"first": 1, "second": 0}
        async with AsyncPostgresSaver.from_conn_string(checkpoint_url(worker_url, schema)) as saver:
            resumed_graph = builder.compile(checkpointer=saver)
            resumed = await resumed_graph.ainvoke(None, run_a, durability="sync")
            await resumed_graph.ainvoke({"completed": []}, run_b, durability="sync")
            checks.extend(
                [
                    CompatibilityCheck("setup_idempotent", True, "setup executed twice"),
                    CompatibilityCheck(
                        "thread_id_isolation",
                        (await saver.aget_tuple(run_a)) is not None
                        and (await saver.aget_tuple(run_b)) is not None,
                        "separate checkpoint threads persisted",
                    ),
                    CompatibilityCheck(
                        "node_replay_is_visible",
                        resumed["completed"] == ["first", "second"]
                        and calls["first"] >= 1
                        and calls["second"] >= 1,
                        "node replay requires RunOperationService idempotency; "
                        f"resumed={resumed['completed']!r}; calls={calls!r}",
                    ),
                ]
            )
        async with await AsyncConnection.connect(checkpoint_url(worker_url, schema)) as connection:
            async with connection.cursor() as cursor:
                await cursor.execute("SHOW search_path")
                search_path = (await cursor.fetchone())[0]
                checks.append(
                    CompatibilityCheck(
                        "schema_search_path",
                        search_path == schema,
                        "checkpoint schema is the only configured search path",
                    )
                )
                try:
                    await cursor.execute("SELECT 1 FROM public.cases LIMIT 1")
                except Exception:
                    checks.append(
                        CompatibilityCheck(
                            "business_table_access_denied", True, "public.cases denied"
                        )
                    )
                else:
                    checks.append(
                        CompatibilityCheck(
                            "business_table_access_denied",
                            False,
                            "checkpoint identity can read public.cases",
                        )
                    )
    except Exception as error:
        checks.append(CompatibilityCheck("database_compatibility", False, type(error).__name__))
    finally:
        try:
            from psycopg import AsyncConnection

            async with await AsyncConnection.connect(database_url) as connection:
                async with connection.cursor() as cursor:
                    await cursor.execute(f"DROP OWNED BY {worker_role}")
                    await cursor.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
                    await cursor.execute(f"DROP ROLE IF EXISTS {worker_role}")
                await connection.commit()
        except Exception as error:
            checks.append(
                CompatibilityCheck("temporary_schema_cleanup", False, type(error).__name__)
            )
        else:
            checks.append(
                CompatibilityCheck("temporary_schema_cleanup", True, "temporary schema removed")
            )
    return checks


# 1. 输入：调用方传入的 candidate、checks。
# 2. 逻辑：写入受控的报告或输出文件，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Path；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def write_report(candidate: dict[str, Any], checks: list[CompatibilityCheck]) -> Path:
    REPORT_DIRECTORY.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    report = {
        "schema_version": 1,
        "candidate_id": candidate["id"],
        "evaluated_at": now.isoformat(),
        "official_evidence_urls": candidate["official_evidence_urls"],
        "checks": [asdict(check) for check in checks],
        "passed": all(check.passed for check in checks),
    }
    content = json.dumps(report, indent=2, sort_keys=True) + "\n"
    report["report_sha256"] = sha256(content.encode("utf-8")).hexdigest()
    path = REPORT_DIRECTORY / now.strftime("%Y%m%dT%H%M%SZ.json")
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


# 1. 输入：调用方传入的 candidate、database_url。
# 2. 逻辑：运行评测、验证或受控命令，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 list[CompatibilityCheck]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
async def run_candidate(
    candidate: dict[str, Any], database_url: str | None
) -> list[CompatibilityCheck]:
    checks = package_checks(candidate)
    if not all(check.passed for check in checks) or database_url is None:
        if database_url is None:
            checks.append(
                CompatibilityCheck("database_compatibility", False, "database URL not supplied")
            )
        return checks
    return [*checks, *await database_checks(database_url)]


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
async def main() -> int:
    args = parse_args()
    database_url = os.environ.get(args.database_url_env)
    exit_code = 0
    for candidate in select_candidates(args.candidate):
        checks = await run_candidate(candidate, database_url)
        passed = all(check.passed for check in checks)
        print(f"{candidate['id']}: {'passed' if passed else 'blocked'}")
        for check in checks:
            print(f"  {'PASS' if check.passed else 'FAIL'} {check.name}: {check.detail}")
        if args.write_report:
            print(f"  report: {write_report(candidate, checks)}")
        exit_code |= int(not passed)
    return exit_code


if __name__ == "__main__":
    if os.name == "nt":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            raise SystemExit(runner.run(main()))
    raise SystemExit(asyncio.run(main()))
