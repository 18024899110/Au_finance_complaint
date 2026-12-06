"""Create Greenfield Plan 01 platform security structures.

Revision ID: 0001_platform_security
Revises:
Create Date: 2026-08-16
"""

from alembic import op

from apps.api.app import models  # noqa: F401
from apps.api.app.db.base import Base

PLAN01_TABLES = (
    "tenants",
    "users",
    "tenant_memberships",
    "membership_role_assignments",
    "permission_grants",
    "resource_permission_grants",
    "approval_requests",
    "approval_decisions",
    "configuration_versions",
    "active_configurations",
    "kill_switch_states",
    "kill_switch_events",
    "audit_logs",
)

revision = "0001_platform_security"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    Base.metadata.create_all(
        op.get_bind(), tables=[Base.metadata.tables[table_name] for table_name in PLAN01_TABLES]
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION reject_audit_log_mutation() RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION 'audit_logs are append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_logs_immutable
          BEFORE UPDATE OR DELETE ON audit_logs
          FOR EACH ROW EXECUTE FUNCTION reject_audit_log_mutation();
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    result = bind.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM audit_logs) OR EXISTS (SELECT 1 FROM approval_requests)"
    ).scalar()
    if result:
        raise RuntimeError("Refusing downgrade: audit or approval history exists")
    op.execute("DROP TRIGGER IF EXISTS audit_logs_immutable ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS reject_audit_log_mutation()")
    Base.metadata.drop_all(bind, tables=[Base.metadata.tables[table_name] for table_name in PLAN01_TABLES])
