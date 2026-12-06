"""Constrain durable attachment-processing job states.

Revision ID: 0010_processing_job_status
Revises: 0009_upload_reservations
"""

from alembic import op

revision = "0010_processing_job_status"
down_revision = "0009_upload_reservations"
branch_labels = None
depends_on = None

PROCESSING_JOB_STATUSES = (
    "'pending', 'processing', 'retry_pending', 'completed', 'failed', 'cancelled'"
)


def upgrade() -> None:
    op.create_check_constraint(
        "ck_processing_jobs_status",
        "attachment_processing_jobs",
        f"status IN ({PROCESSING_JOB_STATUSES})",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_processing_jobs_status",
        "attachment_processing_jobs",
        type_="check",
    )
