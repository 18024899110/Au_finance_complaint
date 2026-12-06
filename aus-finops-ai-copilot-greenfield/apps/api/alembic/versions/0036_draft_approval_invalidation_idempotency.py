"""Make Draft approval invalidation delivery idempotent.

Revision ID: 0036_draft_invalidation_idem
Revises: 0035_reviewer_availability
"""

from alembic import op

revision = "0036_draft_invalidation_idem"
down_revision = "0035_reviewer_availability"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_draft_invalidation_source_operation",
        "draft_approval_invalidations",
        [
            "tenant_id",
            "decision_id",
            "dependency_type",
            "dependency_id",
            "dependency_version",
            "source_operation_id",
        ],
    )


def downgrade() -> None:
    raise RuntimeError(
        "0036_draft_invalidation_idem is forward-only: "
        "removing a delivered-event idempotency boundary is unsafe"
    )
