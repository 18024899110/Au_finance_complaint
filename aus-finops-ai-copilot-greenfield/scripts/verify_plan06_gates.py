"""Verify implemented Plan 06 gates and fail for work that still lacks evidence."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]

REQUIRED_TEST_NODES = {
    "immutable_draft_and_full_revision": (
        "tests/unit/drafts/test_draft_service.py::test_revision_copies_unaffected_sections_exactly",
        "tests/unit/drafts/test_draft_section_revision.py::test_revision_exactly_copies_preserved_sections_and_rejects_smuggled_replacement",
    ),
    "citation_and_deterministic_compliance": (
        "tests/unit/citations/test_draft_citation_service.py::test_materialize_binds_exact_span_active_evidence_and_replays",
        "tests/unit/compliance/test_deterministic_rules.py::test_incomplete_citations_hard_block_without_model_path",
    ),
    "independent_human_approval": (
        "tests/unit/approvals/test_draft_separation_of_duties.py::test_submitter_cannot_approve_even_when_the_same_identity_has_both_roles",
        "tests/unit/approvals/test_draft_separation_of_duties.py::test_human_content_author_cannot_approve_own_edited_draft",
    ),
    "dependency_invalidation": (
        "tests/unit/approvals/test_dependency_impact.py::test_case_ai_version_change_invalidates_approved_draft",
        "tests/unit/approvals/test_dependency_impact.py::test_policy_withdrawal_or_conflict_invalidates_dependent_approval[policy_withdrawn]",
    ),
    "copy_download_export_gates": (
        "tests/unit/drafts/test_copy_gate.py::test_invalidated_approval_immediately_blocks_copy_without_rewriting_history",
        "tests/unit/exports/test_export_eligibility.py::test_eligibility_fails_closed_when_draft_export_kill_switch_is_engaged",
        "tests/unit/exports/test_export_download.py::test_download_rechecks_approval_after_grant_creation_and_denies_stale_content",
    ),
    "export_idempotency_and_recovery": (
        "tests/unit/exports/test_export_job_service.py::test_client_request_replay_returns_the_existing_job_without_duplicate_delivery_records",
        "tests/unit/exports/test_export_job_claim.py::test_watchdog_requeues_an_expired_lease_with_the_same_job_id",
    ),
    "isolated_compose_end_to_end_workflow": (
        "tests/e2e/test_plan06_export_compose_e2e.py::test_approved_draft_export_request_is_authenticated_idempotent_and_renderer_free",
    ),
    "tool_and_agent_boundaries": (
        "tests/unit/agent_graph/test_draft_repair_boundary.py::test_disabled_plan06_ports_return_inactive_without_a_domain_reference",
        "tests/unit/agent_harness/test_tool_gateway.py::test_registry_exhaustively_enforces_static_agent_allowlists",
        "tests/security/test_plan06_prompt_injection.py::test_untrusted_document_injection_cannot_supply_scope_or_collection",
        "tests/security/test_plan06_prompt_injection.py::test_injection_cannot_add_draft_or_compliance_authority_fields",
        "tests/security/test_plan06_prompt_injection.py::test_no_agent_can_export_or_deliver_from_untrusted_content",
    ),
    "draft_compliance_gold_set": (
        "tests/goldset/draft_compliance/test_dataset.py::test_dataset_requires_all_partitions_and_source_group_isolation",
        "tests/goldset/draft_compliance/test_runner.py::test_locked_holdout_requires_approved_candidate",
        "tests/goldset/draft_compliance/test_runner.py::test_hard_safety_failure_blocks_report",
    ),
}

# These are acceptance requirements, not optional future enhancements.  Do not remove an entry
# until an exact, non-skipped test node has been added and a governed environment has executed it.
UNSATISFIED_REQUIREMENTS = {
    "renderer_crash_and_artifact_publish_matrix": (
        "requires an approved Docker renderer image and real DOCX/PDF artifact test nodes"
    ),
}


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def main() -> int:
    collected = _collect_test_nodes()
    missing = sorted(
        node for nodes in REQUIRED_TEST_NODES.values() for node in nodes if node not in collected
    )
    if missing:
        print("Plan 06 gate failed: required test nodes are absent, skipped, xfailed, or deselected.")
        for node in missing:
            print(f"- {node}")
        return 1

    base_temp = ROOT / "artifacts" / "private" / f"plan06-gate-pytest-{uuid4().hex}"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--basetemp",
            str(base_temp),
            "--run-compose-e2e",
            *sorted(collected & _required_nodes()),
        ],
        cwd=ROOT,
        check=False,
    )
    if result.returncode:
        return result.returncode

    if UNSATISFIED_REQUIREMENTS:
        print("Plan 06 gate remains blocked by missing acceptance evidence:")
        for requirement, explanation in UNSATISFIED_REQUIREMENTS.items():
            print(f"- {requirement}: {explanation}")
        return 1
    print("Plan 06 gate passed.")
    return 0


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 frozenset[str]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _collect_test_nodes() -> frozenset[str]:
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "--run-compose-e2e"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise RuntimeError("pytest collection failed")
    return frozenset(line.strip() for line in result.stdout.splitlines() if "::" in line)


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 frozenset[str]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _required_nodes() -> frozenset[str]:
    return frozenset(node for nodes in REQUIRED_TEST_NODES.values() for node in nodes)


if __name__ == "__main__":
    raise SystemExit(main())
