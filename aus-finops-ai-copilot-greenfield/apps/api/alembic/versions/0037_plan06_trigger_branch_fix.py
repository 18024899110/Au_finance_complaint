"""Fix Plan 06 polymorphic insert trigger field access on PostgreSQL.

Revision ID: 0037_plan06_trigger_branch_fix
Revises: 0036_draft_invalidation_idem
"""

from alembic import op

revision = "0037_plan06_trigger_branch_fix"
down_revision = "0036_draft_invalidation_idem"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    # ``NEW`` is a polymorphic record in this shared trigger.  PostgreSQL evaluates a field
    # access before the prior compound condition can protect it, so each table must enter a
    # separate branch before reading a table-specific column.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION validate_plan06_insert() RETURNS trigger AS $$
        DECLARE parent_case uuid; parent_version integer; submitter uuid; author_id uuid;
        BEGIN
          IF TG_TABLE_NAME = 'draft_versions' THEN
            IF NEW.parent_version_id IS NOT NULL THEN
              SELECT case_id, version_no INTO parent_case, parent_version FROM draft_versions
              WHERE tenant_id = NEW.tenant_id AND draft_version_id = NEW.parent_version_id;
              IF parent_case IS NULL OR parent_case <> NEW.case_id OR parent_version >= NEW.version_no THEN
                RAISE EXCEPTION 'Draft parent must be earlier in the same tenant and Case';
              END IF;
            END IF;
          ELSIF TG_TABLE_NAME = 'draft_sections' THEN
            IF NEW.source_parent_section_id IS NOT NULL AND NOT EXISTS (
              SELECT 1 FROM draft_sections parent
              JOIN draft_versions parent_draft ON parent_draft.tenant_id = parent.tenant_id
                AND parent_draft.draft_version_id = parent.draft_version_id
              JOIN draft_versions child_draft ON child_draft.tenant_id = NEW.tenant_id
                AND child_draft.draft_version_id = NEW.draft_version_id
              WHERE parent.tenant_id = NEW.tenant_id
                AND parent.section_id = NEW.source_parent_section_id
                AND parent_draft.case_id = child_draft.case_id
                AND parent_draft.version_no < child_draft.version_no
            ) THEN
              RAISE EXCEPTION 'Copied section parent must be an earlier Draft section in the same Case';
            END IF;
          ELSIF TG_TABLE_NAME = 'draft_citations' THEN
            IF NEW.draft_version_id IS NOT NULL THEN
              IF NEW.section_id IS NULL OR NEW.claim_start_offset IS NULL
                 OR NEW.claim_end_offset IS NULL OR NEW.evidence_version IS NULL
                 OR NEW.evidence_content_hash IS NULL OR NEW.validation_operation_id IS NULL
                 OR NEW.claim_start_offset < 0 OR NEW.claim_end_offset <= NEW.claim_start_offset THEN
                RAISE EXCEPTION 'New Draft Citation must contain an exact section, span, Evidence version, and operation';
              END IF;
              IF NOT EXISTS (
                SELECT 1 FROM draft_versions WHERE tenant_id = NEW.tenant_id
                  AND case_id = NEW.case_id AND draft_version_id = NEW.draft_version_id
              ) THEN
                RAISE EXCEPTION 'Citation Draft scope mismatch';
              END IF;
              IF NOT EXISTS (
                SELECT 1 FROM evidence_items WHERE tenant_id = NEW.tenant_id
                  AND case_id = NEW.case_id AND evidence_id = NEW.evidence_id
                  AND version = NEW.evidence_version AND content_hash = NEW.evidence_content_hash
              ) THEN
                RAISE EXCEPTION 'Citation Evidence version is stale';
              END IF;
            END IF;
          ELSIF TG_TABLE_NAME = 'draft_approval_decisions' THEN
            SELECT submitted_by_id INTO submitter FROM draft_approval_submissions
            WHERE tenant_id = NEW.tenant_id AND submission_id = NEW.submission_id;
            SELECT human_content_author_id INTO author_id FROM draft_versions
            WHERE tenant_id = NEW.tenant_id AND draft_version_id = NEW.draft_version_id;
            IF submitter IS NULL OR NEW.actor_id = submitter
               OR (author_id IS NOT NULL AND NEW.actor_id = author_id) THEN
              RAISE EXCEPTION 'Approval decision requires an independent natural person';
            END IF;
          END IF;
          RETURN NEW;
        END; $$ LANGUAGE plpgsql
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "0037_plan06_trigger_branch_fix is forward-only: restoring an invalid Draft insert trigger is unsafe"
    )
