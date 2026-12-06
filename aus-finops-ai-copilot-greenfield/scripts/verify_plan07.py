"""Fail-closed verification for the governed historical-experience Plan 07 boundary.

This verifier distinguishes implementation evidence from activation evidence.  A successful test
run is not permission to enable tenant experience retrieval: the latter additionally needs a
governed evaluation report, independent approvals, a controlled enablement decision, and a
separately approved production topology.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# The current single Alembic chain includes the development account governance migration.
EXPECTED_MIGRATION_HEAD = "0048_development_account"
OPENAPI_SNAPSHOT = ROOT / "docs" / "api" / "openapi-plan07.json"

REQUIRED_FILES = (
    ROOT / "apps" / "api" / "alembic" / "versions" / "0047_experience_feature_governance.py",
    ROOT / "apps" / "api" / "app" / "routers" / "historical_experiences.py",
    ROOT / "apps" / "api" / "app" / "routers" / "retrieval.py",
    ROOT / "apps" / "milvus_worker" / "experience_projection_builder.py",
    ROOT / "apps" / "api" / "app" / "services" / "experience_retrieval_service.py",
    ROOT / "packages" / "goldset" / "experience" / "contracts.py",
    ROOT / "docs" / "evaluation" / "plan07-experience-evaluation-protocol.md",
    ROOT / "docs" / "migration" / "plan07-historical-case-quarantine.md",
)

REQUIRED_TEST_NODES = {
    "legacy_quarantine": (
        "tests/unit/api/experience/test_experience_api.py::test_legacy_historical_case_upload_is_permanently_gone",
        "tests/unit/api/experience/test_experience_api.py::test_openapi_has_no_generic_experience_search_and_retains_legacy_410",
    ),
    "query_and_scope_boundary": (
        "tests/unit/api/experience/test_experience_query_builder.py::test_verification_rejects_tampered_request_or_scope",
        "tests/security/test_case_qa_readonly.py::test_case_qa_has_no_write_tool_and_only_scoped_experience_search",
        "tests/unit/agent_harness/test_tool_gateway.py::test_registry_exhaustively_enforces_static_agent_allowlists",
    ),
    "publication_and_rescan_recovery": (
        "tests/unit/api/experience/test_experience_publication_service.py::test_knowledge_approval_chunks_jobs_and_outbox_are_staged_together",
        "tests/unit/api/experience/test_experience_rescan_service.py::test_expired_running_rescan_is_requeued_with_new_outbox_version",
        "tests/unit/worker/experience/test_experience_rescan.py::test_processor_failure_is_durably_failed",
    ),
    "milvus_projection_and_reconciliation": (
        "tests/unit/milvus_worker/test_experience_projection_builder.py::test_experience_projection_excludes_source_case_and_uses_deterministic_identity",
        "tests/unit/milvus_worker/test_job_runner.py::test_reconcile_job_completes_only_through_the_source_reconciler",
        "tests/unit/milvus_worker/test_job_runner.py::test_delete_job_removes_entity_and_requires_strong_absence_readback",
    ),
    "synthetic_evaluation_non_activation": (
        "tests/goldset/experience/test_runner.py::test_synthetic_experience_report_is_signed_but_never_activation_eligible",
        "tests/goldset/experience/test_runner.py::test_locked_holdout_requires_separate_approval_reference",
    ),
    "plan07_negative_and_reliability_boundaries": (
        "tests/security/test_experience_hard_boundaries.py::test_api_does_not_expose_a_free_form_historical_experience_search_endpoint",
        "tests/e2e/test_historical_experience_agent_use.py::test_only_qa_and_draft_receive_the_historical_experience_search_capability",
        "tests/integration/reliability/test_experience_worker_recovery.py::test_duplicate_rescan_delivery_without_a_lease_does_not_process_or_mutate",
    ),
}


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str


# 1. 输入：调用方传入的 command、capture_output。
# 2. 逻辑：运行评测、验证或受控命令，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 subprocess.CompletedProcess[str]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _run(command: Sequence[str], *, capture_output: bool = True) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command,
            cwd=ROOT,
            check=False,
            capture_output=capture_output,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as error:
        return subprocess.CompletedProcess(command, 127, "", str(error))


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 frozenset[str]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _migration_heads() -> frozenset[str]:
    revisions: set[str] = set()
    parents: set[str] = set()
    for migration in (ROOT / "apps" / "api" / "alembic" / "versions").glob("*.py"):
        module = ast.parse(migration.read_text(encoding="utf-8"), filename=str(migration))
        for statement in module.body:
            if not isinstance(statement, ast.Assign):
                continue
            names = {target.id for target in statement.targets if isinstance(target, ast.Name)}
            if "revision" in names and isinstance(statement.value, ast.Constant):
                if isinstance(statement.value.value, str):
                    revisions.add(statement.value.value)
            if "down_revision" in names:
                parents.update(_string_literals(statement.value))
    return frozenset(revisions - parents)


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 frozenset[str]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _string_literals(value: ast.expr) -> frozenset[str]:
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return frozenset({value.value})
    if isinstance(value, (ast.List, ast.Set, ast.Tuple)):
        return frozenset(
            item.value
            for item in value.elts
            if isinstance(item, ast.Constant) and isinstance(item.value, str)
        )
    return frozenset()


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[Check, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def static_checks() -> tuple[Check, ...]:
    checks = [
        Check("required_files", all(path.is_file() for path in REQUIRED_FILES), "required Plan 07 files exist"),
        Check(
            "single_migration_head",
            _migration_heads() == frozenset({EXPECTED_MIGRATION_HEAD}),
            f"expected only {EXPECTED_MIGRATION_HEAD}, found {sorted(_migration_heads())}",
        ),
        _openapi_check(),
        _legacy_route_check(),
        _projection_field_check(),
        _prohibited_log_check(),
        _evaluation_contract_check(),
        _reconciliation_contract_check(),
    ]
    return tuple(checks)


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Check；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _openapi_check() -> Check:
    try:
        from scripts.export_openapi import canonical_openapi

        snapshot = json.loads(OPENAPI_SNAPSHOT.read_text(encoding="utf-8"))
        from apps.api.app.main import app

        current = canonical_openapi(app.openapi())
        paths = _mapping(snapshot.get("paths"))
        legacy = _mapping(_mapping(paths.get("/api/v1/historical-cases")).get("post"))
        retired_search = _mapping(_mapping(paths.get("/retrieval/search")).get("post"))
        no_search_endpoint = not any(
            "experience" in path and "search" in path for path in paths if isinstance(path, str)
        )
        valid = (
            current == snapshot
            and "410" in _mapping(legacy.get("responses"))
            and "410" in _mapping(retired_search.get("responses"))
            and no_search_endpoint
        )
        return Check("openapi_and_retired_routes", valid, "snapshot must match current API and retain both 410 routes")
    except (ImportError, OSError, ValueError, json.JSONDecodeError) as error:
        return Check("openapi_and_retired_routes", False, f"cannot validate OpenAPI: {error}")


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Check；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _legacy_route_check() -> Check:
    historical = (ROOT / "apps" / "api" / "app" / "routers" / "historical_experiences.py").read_text(encoding="utf-8")
    retrieval = (ROOT / "apps" / "api" / "app" / "routers" / "retrieval.py").read_text(encoding="utf-8")
    valid = (
        "LegacyHistoricalCaseRetirement" in historical
        and "HTTP_410_GONE" in historical
        and '"/retrieval/search"' in retrieval
        and "HTTP_410_GONE" in retrieval
    )
    return Check("legacy_path_isolation", valid, "legacy upload and generic retrieval routes must be permanently retired")


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Check；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _projection_field_check() -> Check:
    source = (ROOT / "apps" / "milvus_worker" / "experience_projection_builder.py").read_text(encoding="utf-8")
    prohibited = ("source_case_relation_ref", "source_case_id", "customer_id", "pseudonym_map")
    # The builder rejects forbidden fields by name; this scan guards its emitted record allowlist.
    record_start = source.find("def to_milvus_record")
    record_source = source[record_start:] if record_start >= 0 else ""
    leaked = tuple(field for field in prohibited if f'"{field}":' in record_source)
    return Check(
        "milvus_projection_prohibited_fields",
        not leaked,
        "Milvus emitted record excludes source Case and customer identifiers" if not leaked else f"leaked: {leaked}",
    )


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Check；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _prohibited_log_check() -> Check:
    pattern = re.compile(
        r"(?:logger|log|logging)\s*\.\s*\w+\s*\([^\n]*(?:raw_query|rewritten_query|source_text|customer_id|pseudonym_map)",
        re.IGNORECASE,
    )
    matches: list[str] = []
    for path in (ROOT / "apps" / "milvus_worker").rglob("*.py"):
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if pattern.search(line):
                matches.append(f"{path.relative_to(ROOT)}:{line_number}")
    return Check(
        "prohibited_log_scan",
        not matches,
        "no raw query, source text, customer ID, or pseudonym map is logged"
        if not matches
        else "prohibited logging references: " + ", ".join(matches),
    )


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Check；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _evaluation_contract_check() -> Check:
    contract = ROOT / "packages" / "goldset" / "experience" / "contracts.py"
    protocol = ROOT / "docs" / "evaluation" / "plan07-experience-evaluation-protocol.md"
    source = contract.read_text(encoding="utf-8") if contract.is_file() else ""
    protocol_text = protocol.read_text(encoding="utf-8") if protocol.is_file() else ""
    valid = "activation_eligible: Literal[False] = False" in source and "activation_eligible" in protocol_text
    return Check(
        "synthetic_evaluation_schema",
        valid,
        "evaluation report schema hard-codes activation_eligible=false and protocol documents it"
        if valid
        else "evaluation report schema/protocol does not prove the non-activation invariant",
    )


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Check；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _reconciliation_contract_check() -> Check:
    reconciler = ROOT / "apps" / "milvus_worker" / "postgres_ports.py"
    tests = ROOT / "tests" / "unit" / "milvus_worker" / "test_postgres_source_reconciler.py"
    valid = reconciler.is_file() and tests.is_file() and "reconcile" in reconciler.read_text(encoding="utf-8")
    return Check(
        "milvus_reconciliation_contract",
        valid,
        "PostgreSQL source-level reconciliation implementation and tests exist"
        if valid
        else "source-level Milvus reconciliation evidence is missing",
    )


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _mapping(value: object) -> dict[str, object]:
    return dict(value) if isinstance(value, Mapping) else {}


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 frozenset[str]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def collect_test_nodes() -> frozenset[str]:
    result = _run([sys.executable, "-m", "pytest", "--collect-only", "-q", *_test_paths()])
    if result.returncode:
        raise RuntimeError(f"pytest collection failed:\n{result.stdout}\n{result.stderr}")
    return frozenset(line.strip() for line in result.stdout.splitlines() if "::" in line)


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _test_paths() -> tuple[str, ...]:
    return tuple(sorted({node.split("::", 1)[0] for node in _required_nodes()}))


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 frozenset[str]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _required_nodes() -> frozenset[str]:
    return frozenset(node for nodes in REQUIRED_TEST_NODES.values() for node in nodes)


# 1. 输入：调用方传入的 collected。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Check；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def test_node_check(collected: Iterable[str]) -> Check:
    missing = sorted(_required_nodes() - frozenset(collected))
    detail = "all required non-optional Plan 07 evidence nodes are collected"
    if missing:
        detail = "missing, skipped, xfailed, or deselected: " + ", ".join(missing)
    return Check("required_test_nodes", not missing, detail)


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：运行评测、验证或受控命令，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Check；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def run_required_tests() -> Check:
    with tempfile.TemporaryDirectory(prefix="plan07-pytest-") as directory:
        report = Path(directory) / "report.xml"
        result = _run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                f"--junitxml={report}",
                *sorted(_required_nodes()),
            ]
        )
        if result.returncode:
            return Check("required_tests", False, _command_detail(result))
        skipped = _junit_skips(report)
        if skipped:
            return Check("required_tests", False, f"required test nodes were skipped: {', '.join(skipped)}")
        return Check("required_tests", True, "all required Plan 07 evidence nodes passed without skips")


# 1. 输入：调用方传入的 report。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _junit_skips(report: Path) -> tuple[str, ...]:
    try:
        root = ElementTree.parse(report).getroot()
    except (ElementTree.ParseError, OSError):
        return ("JUnit report missing or unreadable",)
    return tuple(
        f"{case.get('classname', '')}::{case.get('name', '')}"
        for case in root.iter("testcase")
        if case.find("skipped") is not None
    )


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[Check, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def service_and_migration_checks() -> tuple[Check, ...]:
    services = _compose_services()
    service_check = Check(
        "required_development_services",
        all(services.get(name) == "healthy" for name in ("api", "postgres", "milvus")),
        ", ".join(f"{name}={services.get(name, 'missing')}" for name in ("api", "postgres", "milvus")),
    )
    if not service_check.passed:
        return (service_check, Check("database_migration_head", False, "not run because a required service is unavailable"))
    current = _run(
        [
            "docker",
            "compose",
            "run",
            "--rm",
            "--no-deps",
            "api",
            "python",
            "-m",
            "alembic",
            "-c",
            "/app/apps/api/alembic.ini",
            "current",
        ]
    )
    output = f"{current.stdout}\n{current.stderr}"
    at_head = current.returncode == 0 and f"{EXPECTED_MIGRATION_HEAD} (head)" in output
    migration = Check("database_migration_head", at_head, _command_detail(current))
    return (service_check, migration)


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, str]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _compose_services() -> dict[str, str]:
    result = _run(["docker", "compose", "ps", "--format", "json"])
    if result.returncode:
        return {}
    services: dict[str, str] = {}
    for line in result.stdout.splitlines():
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(value, dict):
            continue
        service = value.get("Service")
        health = value.get("Health")
        if isinstance(service, str):
            services[service] = health if isinstance(health, str) else str(value.get("State", "unknown"))
    return services


# 1. 输入：调用方传入的 report。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def activation_blockers(*, report: Path | None) -> tuple[str, ...]:
    blockers = [
        "no approved privacy/quality/re-identification Gold Set report is bound to this verification",
        "no tenant-specific four-eyes controlled-enablement decision is bound to this verification",
        "no separately approved production topology, migration rehearsal, cutover, rollback, and Kill Switch drill exists",
        "no approved tenant_experience_chunks Alias activation evidence is bound to this verification",
        "full Plan 07 lifecycle, negative-security, and reliability E2E suite remains incomplete",
    ]
    if report is not None:
        from packages.evaluation.experience.report import verify_report_integrity
        from packages.goldset.experience.contracts import ExperienceEvaluationReport

        try:
            value = ExperienceEvaluationReport.model_validate_json(report.read_text(encoding="utf-8"))
            if not verify_report_integrity(value):
                blockers.append("provided evaluation report failed integrity validation")
        except (OSError, ValueError):
            blockers.append("provided evaluation report is missing or invalid")
    else:
        blockers.append("no evaluation report was supplied; synthetic smoke tests cannot authorize activation")
    return tuple(blockers)


# 1. 输入：调用方传入的 result。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _command_detail(result: subprocess.CompletedProcess[str]) -> str:
    output = "\n".join(part.strip() for part in (result.stdout, result.stderr) if part.strip())
    return f"exit={result.returncode}" + (f"; {output[-800:]}" if output else "")


# 1. 输入：调用方传入的 checks、heading。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _print(checks: Iterable[Check], *, heading: str) -> bool:
    print(heading)
    passed = True
    for check in checks:
        status = "PASS" if check.passed else "FAIL"
        print(f"[{status}] {check.name}: {check.detail}")
        passed = passed and check.passed
    return passed


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, help="optional signed Plan 07 evaluation report")
    parser.add_argument(
        "--skip-live-checks",
        action="store_true",
        help="only inspect source and test-node contracts; never use this mode for an acceptance record",
    )
    args = parser.parse_args()

    implementation = list(static_checks())
    try:
        implementation.append(test_node_check(collect_test_nodes()))
    except RuntimeError as error:
        implementation.append(Check("required_test_nodes", False, str(error)))
    if not args.skip_live_checks and all(check.passed for check in implementation):
        implementation.extend(service_and_migration_checks())
        implementation.append(run_required_tests())

    implementation_passed = _print(implementation, heading="Plan 07 implementation evidence")
    blockers = activation_blockers(report=args.report)
    print("Plan 07 activation blockers")
    for blocker in blockers:
        print(f"[BLOCKED] {blocker}")
    if not implementation_passed:
        return 1
    print("Implementation evidence passed, but tenant historical-experience activation remains blocked.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
