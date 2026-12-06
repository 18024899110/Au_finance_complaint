"""Shape checks for the Plan 06 expand migration.

PostgreSQL trigger behavior is covered by integration deployments; these checks make the required
tenant-leading and immutable schema contract visible without a database fixture.
"""

from __future__ import annotations

import importlib.util

import apps.api.app.models  # noqa: F401 - register all declarative models
from apps.api.app.db.base import Base
from tests.support.paths import repository_root

ROOT = repository_root(__file__)
MIGRATION = (
    ROOT / "apps" / "api" / "alembic" / "versions" / "0032_draft_compliance_export_expand.py"
)
HARDENING_MIGRATION = (
    ROOT / "apps" / "api" / "alembic" / "versions" / "0033_draft_scope_hardening.py"
)
REVIEW_TASK_STATE_MIGRATION = (
    ROOT / "apps" / "api" / "alembic" / "versions" / "0034_draft_review_task_states.py"
)
INVALIDATION_IDEMPOTENCY_MIGRATION = (
    ROOT
    / "apps"
    / "api"
    / "alembic"
    / "versions"
    / "0036_draft_approval_invalidation_idempotency.py"
)
TRIGGER_BRANCH_FIX_MIGRATION = (
    ROOT / "apps" / "api" / "alembic" / "versions" / "0037_plan06_trigger_branch_fix.py"
)
REVIEW_TASK_ASSIGNMENT_MIGRATION = (
    ROOT / "apps" / "api" / "alembic" / "versions" / "0038_review_task_assignment_projection.py"
)


def test_plan06_models_register_all_required_tables() -> None:
    required = {
        "draft_template_versions",
        "draft_versions",
        "draft_sections",
        "draft_basis_snapshots",
        "draft_basis_items",
        "draft_version_states",
        "draft_version_events",
        "draft_citations",
        "compliance_evaluations",
        "compliance_findings",
        "compliance_finding_evidence",
        "compliance_finding_dispositions",
        "draft_review_tasks",
        "draft_review_task_states",
        "draft_review_task_events",
        "draft_approval_submissions",
        "draft_approval_decisions",
        "draft_approval_invalidations",
        "export_jobs",
        "export_attempts",
        "export_artifacts",
        "export_download_grants",
        "export_download_receipts",
    }
    assert required <= set(Base.metadata.tables)


def test_plan06_schema_has_tenant_leading_uniqueness_and_cas_columns() -> None:
    draft_versions = Base.metadata.tables["draft_versions"]
    assert {"tenant_id", "case_id", "version_no"} <= {
        column.name for constraint in draft_versions.constraints for column in constraint.columns
    }
    assert "state_version" in Base.metadata.tables["draft_version_states"].c
    assert "state_version" in Base.metadata.tables["draft_review_task_states"].c
    assert {
        "case_id",
        "draft_version_id",
        "task_type",
        "domain_target_type",
        "domain_target_id",
    } <= set(Base.metadata.tables["draft_review_task_states"].c.keys())
    assert {"lease_owner", "lease_token", "lease_expires_at", "heartbeat_at"} <= set(
        Base.metadata.tables["export_jobs"].c.keys()
    )


def test_plan06_migration_targets_current_greenfield_head() -> None:
    spec = importlib.util.spec_from_file_location("plan06_expand", MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "0032_draft_compliance_export"
    assert module.down_revision == "0031_policy_bundle_issue_scope"
    assert "validate_plan06_insert" in MIGRATION.read_text(encoding="utf-8")


def test_plan06_scope_hardening_follows_expand_migration() -> None:
    spec = importlib.util.spec_from_file_location("plan06_hardening", HARDENING_MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "0032_draft_compliance_export"
    source = HARDENING_MIGRATION.read_text(encoding="utf-8")
    assert "validate_plan06_approval_decision" in source
    assert "uq_open_draft_review_task" in source


def test_plan06_review_task_state_migration_enforces_open_identity_uniqueness() -> None:
    spec = importlib.util.spec_from_file_location("plan06_review_task_states", REVIEW_TASK_STATE_MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "0033_draft_scope_hardening"
    source = REVIEW_TASK_STATE_MIGRATION.read_text(encoding="utf-8")
    assert "uq_draft_review_task_open_target" in source
    assert "status IN ('open', 'assigned', 'in_review')" in source


def test_plan06_invalidation_migration_matches_the_model_idempotency_constraint() -> None:
    constraint = next(
        item
        for item in Base.metadata.tables["draft_approval_invalidations"].constraints
        if item.name == "uq_draft_invalidation_source_operation"
    )
    assert tuple(column.name for column in constraint.columns) == (
        "tenant_id",
        "decision_id",
        "dependency_type",
        "dependency_id",
        "dependency_version",
        "source_operation_id",
    )
    spec = importlib.util.spec_from_file_location(
        "plan06_invalidation_idempotency", INVALIDATION_IDEMPOTENCY_MIGRATION
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "0036_draft_invalidation_idem"
    assert module.down_revision == "0035_reviewer_availability"


def test_plan06_trigger_fix_follows_the_invalidation_migration() -> None:
    spec = importlib.util.spec_from_file_location("plan06_trigger_branch_fix", TRIGGER_BRANCH_FIX_MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "0037_plan06_trigger_branch_fix"
    assert module.down_revision == "0036_draft_invalidation_idem"
    source = TRIGGER_BRANCH_FIX_MIGRATION.read_text(encoding="utf-8")
    assert "IF TG_TABLE_NAME = 'draft_versions' THEN" in source
    assert "ELSIF TG_TABLE_NAME = 'draft_sections' THEN" in source


def test_plan06_review_task_assignment_projection_follows_trigger_fix() -> None:
    spec = importlib.util.spec_from_file_location(
        "plan06_review_task_assignment", REVIEW_TASK_ASSIGNMENT_MIGRATION
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "0038_review_task_assignment"
    assert module.down_revision == "0037_plan06_trigger_branch_fix"
    source = REVIEW_TASK_ASSIGNMENT_MIGRATION.read_text(encoding="utf-8")
    assert "draft_review_tasks_assignment_only" in source
    assert "NEW.assigned_to" not in source
