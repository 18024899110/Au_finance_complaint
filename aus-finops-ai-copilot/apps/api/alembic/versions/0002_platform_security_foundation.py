"""Platform security foundation: tenant memberships, grants, approvals, and audit controls.

The migration uses an expand/backfill shape. Legacy user values remain available under
``legacy_*`` columns for reconciliation; runtime authorization must use memberships.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | None = None
depends_on: str | None = None

ZERO_UUID = "00000000-0000-0000-0000-000000000000"
ROLE_MAP = {
    "operator": "case_handler",
    "reviewer": "compliance_reviewer",
    "compliance_lead": "compliance_reviewer",
    "admin": "system_administrator",
}


def _uuid_default() -> sa.TextClause:
    return sa.text("uuid_generate_v4()")


def _timestamps() -> list[sa.Column[Any]]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    ]


def _create_tables() -> None:
    op.create_table(
        "tenant_memberships",
        sa.Column("membership_id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=_uuid_default()),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("tenants.tenant_id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        *_timestamps(),
        sa.CheckConstraint("status IN ('active', 'suspended', 'revoked')", name="ck_membership_status"),
    )
    op.create_index("ix_memberships_tenant_status", "tenant_memberships", ["tenant_id", "status"])
    op.create_index("ix_memberships_user", "tenant_memberships", ["user_id"])
    op.create_index(
        "uq_memberships_active_tenant_user",
        "tenant_memberships",
        ["tenant_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "membership_role_assignments",
        sa.Column("assignment_id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=_uuid_default()),
        sa.Column("membership_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("tenant_memberships.membership_id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("granted_by", postgresql.UUID(as_uuid=True)),
        sa.Column("grant_request_id", postgresql.UUID(as_uuid=True)),
        *_timestamps(),
        sa.CheckConstraint(
            "role IN ('case_handler', 'compliance_reviewer', 'knowledge_manager', 'system_administrator', 'audit_risk_reader')",
            name="ck_membership_role",
        ),
        sa.CheckConstraint("status IN ('active', 'suspended', 'revoked')", name="ck_role_assignment_status"),
    )
    op.create_index("ix_role_assignments_membership_status", "membership_role_assignments", ["membership_id", "status"])
    op.create_index(
        "uq_role_assignments_active",
        "membership_role_assignments",
        ["membership_id", "role"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "permission_grants",
        sa.Column("grant_id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=_uuid_default()),
        sa.Column("membership_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("tenant_memberships.membership_id", ondelete="CASCADE"), nullable=False),
        sa.Column("permission", sa.String(100), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("granted_by", postgresql.UUID(as_uuid=True)),
        sa.Column("grant_request_id", postgresql.UUID(as_uuid=True)),
        *_timestamps(),
        sa.CheckConstraint("status IN ('active', 'suspended', 'revoked')", name="ck_permission_grant_status"),
    )
    op.create_index("ix_permission_grants_membership_status", "permission_grants", ["membership_id", "status"])
    op.create_index(
        "uq_permission_grants_active",
        "permission_grants",
        ["membership_id", "permission"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "resource_permission_grants",
        sa.Column("grant_id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=_uuid_default()),
        sa.Column("membership_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("tenant_memberships.membership_id", ondelete="CASCADE"), nullable=False),
        sa.Column("resource_type", sa.String(30), nullable=False),
        sa.Column("resource_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("permission", sa.String(100), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("granted_by", postgresql.UUID(as_uuid=True)),
        sa.Column("grant_request_id", postgresql.UUID(as_uuid=True)),
        *_timestamps(),
        sa.CheckConstraint("resource_type IN ('case', 'policy', 'experience', 'tenant')", name="ck_resource_type"),
        sa.CheckConstraint("status IN ('active', 'suspended', 'revoked')", name="ck_resource_grant_status"),
    )
    op.create_index("ix_resource_grants_membership_status", "resource_permission_grants", ["membership_id", "status"])
    op.create_index("ix_resource_grants_resource", "resource_permission_grants", ["resource_type", "resource_id"])
    op.create_index(
        "uq_resource_grants_active",
        "resource_permission_grants",
        ["membership_id", "resource_type", "resource_id", "permission"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "approval_requests",
        sa.Column("request_id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=_uuid_default()),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("tenants.tenant_id", ondelete="CASCADE"), nullable=False),
        sa.Column("purpose", sa.String(50), nullable=False),
        sa.Column("target_type", sa.String(80), nullable=False),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("target_version", sa.Integer, nullable=False),
        sa.Column("target_hash", sa.String(128), nullable=False),
        sa.Column("proposed_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("status IN ('pending', 'approved', 'rejected', 'cancelled', 'expired')", name="ck_approval_request_status"),
    )
    op.create_index("ix_approval_requests_tenant_status", "approval_requests", ["tenant_id", "status"])
    op.create_index("ix_approval_requests_target", "approval_requests", ["target_type", "target_id", "target_version"])

    op.create_table(
        "approval_decisions",
        sa.Column("decision_id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=_uuid_default()),
        sa.Column("request_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("approval_requests.request_id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("actor_roles", postgresql.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("decision IN ('approved', 'rejected')", name="ck_approval_decision"),
        sa.UniqueConstraint("request_id", "actor_id", name="uq_approval_decisions_actor"),
    )
    op.create_index("ix_approval_decisions_request", "approval_decisions", ["request_id", "decided_at"])

    op.create_table(
        "configuration_versions",
        sa.Column("configuration_version_id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=_uuid_default()),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("tenants.tenant_id", ondelete="CASCADE")),
        sa.Column("key", sa.String(150), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("schema_version", sa.String(40), nullable=False),
        sa.Column("payload", postgresql.JSONB, nullable=False),
        sa.Column("payload_hash", sa.String(128), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("status IN ('draft', 'approved', 'active', 'superseded', 'withdrawn')", name="ck_configuration_status"),
    )
    op.create_index("ix_configuration_versions_tenant_key", "configuration_versions", ["tenant_id", "key", "version"])
    op.create_index(
        "uq_configuration_versions_scope_key_version",
        "configuration_versions",
        [sa.text(f"COALESCE(tenant_id, '{ZERO_UUID}'::uuid)"), "key", "version"],
        unique=True,
    )

    op.create_table(
        "active_configurations",
        sa.Column("active_configuration_id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=_uuid_default()),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("tenants.tenant_id", ondelete="CASCADE")),
        sa.Column("key", sa.String(150), nullable=False),
        sa.Column("configuration_version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("configuration_versions.configuration_version_id"), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        *_timestamps(),
    )
    op.create_index(
        "uq_active_configurations_scope_key",
        "active_configurations",
        [sa.text(f"COALESCE(tenant_id, '{ZERO_UUID}'::uuid)"), "key"],
        unique=True,
    )

    op.create_table(
        "kill_switch_states",
        sa.Column("kill_switch_id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=_uuid_default()),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("tenants.tenant_id", ondelete="CASCADE")),
        sa.Column("scope", sa.String(20), nullable=False),
        sa.Column("feature_key", sa.String(150)),
        sa.Column("state", sa.String(20), nullable=False, server_default="disengaged"),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("engaged_reason", sa.Text),
        sa.Column("engaged_by", postgresql.UUID(as_uuid=True)),
        sa.Column("restore_request_id", postgresql.UUID(as_uuid=True)),
        *_timestamps(),
        sa.CheckConstraint("scope IN ('global', 'tenant', 'feature')", name="ck_kill_switch_scope"),
        sa.CheckConstraint("state IN ('disengaged', 'engaged', 'restore_pending')", name="ck_kill_switch_state"),
    )
    op.create_index(
        "uq_kill_switch_scope_target",
        "kill_switch_states",
        [sa.text(f"COALESCE(tenant_id, '{ZERO_UUID}'::uuid)"), "scope", sa.text("COALESCE(feature_key, '')")],
        unique=True,
    )
    op.create_index("ix_kill_switch_tenant_state", "kill_switch_states", ["tenant_id", "state"])

    op.create_table(
        "kill_switch_events",
        sa.Column("event_id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=_uuid_default()),
        sa.Column("kill_switch_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("kill_switch_states.kill_switch_id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_state", sa.String(20)),
        sa.Column("to_state", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("approval_request_id", postgresql.UUID(as_uuid=True)),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_kill_switch_events_switch_time", "kill_switch_events", ["kill_switch_id", "occurred_at"])

    op.create_table(
        "migration_runs",
        sa.Column("migration_run_id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=_uuid_default()),
        sa.Column("revision", sa.String(40), nullable=False),
        sa.Column("batch_key", sa.String(120), nullable=False),
        sa.Column("input_count", sa.Integer, nullable=False),
        sa.Column("output_count", sa.Integer, nullable=False),
        sa.Column("checksum", sa.String(128), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("details", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        *_timestamps(),
        sa.UniqueConstraint("revision", "batch_key", name="uq_migration_runs_revision_batch"),
    )
    op.create_index("ix_migration_runs_revision_created", "migration_runs", ["revision", "created_at"])


def _rename_legacy_columns() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("users")}
    if "tenant_id" in columns:
        op.alter_column("users", "tenant_id", new_column_name="legacy_tenant_id", nullable=True)
    if "role" in columns:
        op.alter_column("users", "role", new_column_name="legacy_role", nullable=True)


def _upgrade_audit_columns() -> None:
    op.add_column("audit_logs", sa.Column("actor_type", sa.String(30), nullable=False, server_default="system"))
    op.add_column("audit_logs", sa.Column("actor_membership_id", postgresql.UUID(as_uuid=True)))
    op.add_column("audit_logs", sa.Column("actor_roles", postgresql.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")))
    op.add_column("audit_logs", sa.Column("request_id", postgresql.UUID(as_uuid=True)))
    op.add_column("audit_logs", sa.Column("event_version", sa.Integer, nullable=False, server_default="1"))
    op.add_column("audit_logs", sa.Column("data_classification", sa.String(30), nullable=False, server_default="operational"))
    op.execute("UPDATE audit_logs SET actor_type = CASE WHEN actor_id IS NULL THEN 'system' ELSE 'human' END")
    op.execute(
        "UPDATE audit_logs SET actor_roles = jsonb_build_array(actor_role) "
        "WHERE actor_role IS NOT NULL AND actor_roles = '[]'::jsonb"
    )
    op.create_index("ix_audit_logs_actor_membership", "audit_logs", ["actor_membership_id"])


def _backfill_legacy_users() -> None:
    connection = op.get_bind()
    if connection.execute(
        sa.text("SELECT 1 FROM migration_runs WHERE revision = '0002' AND batch_key = 'legacy_user_backfill'")
    ).first():
        return

    users = connection.execute(
        sa.text("SELECT user_id, legacy_tenant_id, legacy_role::text AS legacy_role, is_active FROM users ORDER BY user_id")
    ).mappings().all()
    unknown_roles: set[str] = set()
    fingerprint_rows: list[str] = []
    for user in users:
        user_id = user["user_id"]
        tenant_id = user["legacy_tenant_id"]
        legacy_role = str(user["legacy_role"]) if user["legacy_role"] is not None else None
        status = "active" if user["is_active"] else "suspended"
        fingerprint_rows.append(f"{user_id}|{tenant_id}|{legacy_role}|{status}")
        membership_id = connection.execute(
            sa.text(
                "SELECT membership_id FROM tenant_memberships "
                "WHERE tenant_id = :tenant_id AND user_id = :user_id ORDER BY created_at LIMIT 1"
            ),
            {"tenant_id": tenant_id, "user_id": user_id},
        ).scalar_one_or_none()
        if membership_id is None:
            membership_id = connection.execute(
                sa.text(
                    "INSERT INTO tenant_memberships (tenant_id, user_id, status) "
                    "VALUES (:tenant_id, :user_id, :status) RETURNING membership_id"
                ),
                {"tenant_id": tenant_id, "user_id": user_id, "status": status},
            ).scalar_one()

        mapped_role = ROLE_MAP.get(legacy_role or "")
        if mapped_role is None:
            if legacy_role:
                unknown_roles.add(legacy_role)
            continue
        exists = connection.execute(
            sa.text(
                "SELECT 1 FROM membership_role_assignments "
                "WHERE membership_id = :membership_id AND role = :role"
            ),
            {"membership_id": membership_id, "role": mapped_role},
        ).first()
        if exists is None:
            connection.execute(
                sa.text(
                    "INSERT INTO membership_role_assignments (membership_id, role, status) "
                    "VALUES (:membership_id, :role, 'active')"
                ),
                {"membership_id": membership_id, "role": mapped_role},
            )

    connection.execute(
        sa.text(
            "UPDATE audit_logs AS audit SET actor_membership_id = membership.membership_id "
            "FROM tenant_memberships AS membership "
            "WHERE audit.actor_membership_id IS NULL "
            "AND audit.actor_id = membership.user_id "
            "AND audit.tenant_id = membership.tenant_id"
        )
    )
    details = {"unknown_roles": sorted(unknown_roles)}
    checksum = hashlib.sha256("\n".join(fingerprint_rows).encode("utf-8")).hexdigest()
    connection.execute(
        sa.text(
            "INSERT INTO migration_runs "
            "(revision, batch_key, input_count, output_count, checksum, status, details) "
            "VALUES ('0002', 'legacy_user_backfill', :input_count, :output_count, :checksum, 'completed', CAST(:details AS jsonb))"
        ),
        {
            "input_count": len(users),
            "output_count": len(users),
            "checksum": checksum,
            "details": json.dumps(details),
        },
    )


def _create_triggers() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is immutable';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_logs_immutable
        BEFORE UPDATE OR DELETE ON audit_logs
        FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_mutation();
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_self_approval_decision()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE proposer UUID;
        BEGIN
            SELECT proposed_by INTO proposer FROM approval_requests WHERE request_id = NEW.request_id;
            IF proposer IS NOT NULL AND proposer = NEW.actor_id THEN
                RAISE EXCEPTION 'approval requester cannot decide their own request';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER approval_decisions_no_self_approval
        BEFORE INSERT OR UPDATE ON approval_decisions
        FOR EACH ROW EXECUTE FUNCTION prevent_self_approval_decision();
        """
    )


def upgrade() -> None:
    _rename_legacy_columns()
    _create_tables()
    _upgrade_audit_columns()
    _backfill_legacy_users()
    _create_triggers()


def _guard_downgrade() -> None:
    connection = op.get_bind()
    started_at = connection.execute(
        sa.text(
            "SELECT created_at FROM migration_runs "
            "WHERE revision = '0002' AND batch_key = 'legacy_user_backfill' "
            "ORDER BY created_at DESC LIMIT 1"
        )
    ).scalar_one_or_none()
    if started_at is None:
        return
    has_new_data = connection.execute(
        sa.text(
            "SELECT EXISTS ("
            "SELECT 1 FROM approval_requests "
            "UNION ALL SELECT 1 FROM approval_decisions "
            "UNION ALL SELECT 1 FROM audit_logs WHERE occurred_at > :started_at"
            ")"
        ),
        {"started_at": started_at},
    ).scalar_one()
    if has_new_data:
        raise RuntimeError("refuse downgrade: post-0002 audit or approval data exists")


def downgrade() -> None:
    _guard_downgrade()
    op.execute("DROP TRIGGER IF EXISTS approval_decisions_no_self_approval ON approval_decisions")
    op.execute("DROP FUNCTION IF EXISTS prevent_self_approval_decision()")
    op.execute("DROP TRIGGER IF EXISTS audit_logs_immutable ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS prevent_audit_log_mutation()")

    for table in [
        "migration_runs",
        "kill_switch_events",
        "kill_switch_states",
        "active_configurations",
        "configuration_versions",
        "approval_decisions",
        "approval_requests",
        "resource_permission_grants",
        "permission_grants",
        "membership_role_assignments",
        "tenant_memberships",
    ]:
        op.drop_table(table)

    op.drop_index("ix_audit_logs_actor_membership", table_name="audit_logs")
    for column in [
        "data_classification",
        "event_version",
        "request_id",
        "actor_roles",
        "actor_membership_id",
        "actor_type",
    ]:
        op.drop_column("audit_logs", column)

    op.alter_column("users", "legacy_tenant_id", new_column_name="tenant_id", nullable=False)
    op.alter_column("users", "legacy_role", new_column_name="role", nullable=False)
