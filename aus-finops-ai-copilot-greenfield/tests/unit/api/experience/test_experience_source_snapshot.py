from uuid import uuid4

import pytest
from sqlalchemy import select

from apps.api.app.models.experience_operations import ExperienceSourceSnapshotItem
from apps.api.app.models.historical_experience import ExperienceSourceSnapshot
from apps.api.app.services.experience_source_snapshot_service import (
    ExperienceSourceSnapshotService,
    SourceSnapshotCreateRequest,
    SourceSnapshotItemInput,
)
from packages.schemas.experience import MinimizedExperienceInput


def _request():
    return SourceSnapshotCreateRequest(
        tenant_id=uuid4(),
        source_case_relation_ref="a" * 64,
        source_case_version=2,
        approved_draft_version_id=uuid4(),
        draft_content_hash="b" * 64,
        compliance_evaluation_id=uuid4(),
        approval_decision_id=uuid4(),
        minimized_input=MinimizedExperienceInput(
            snapshot_id=uuid4(),
            structured_case_categories={"product": "card"},
            verified_fact_statements=("A verified, minimized statement",),
            final_outcome_category="resolved",
            necessary_approved_draft_sections=("outcome summary",),
            compliance_categories=("passed",),
            historical_policy_refs=("policy:version",),
        ),
        items=(
            SourceSnapshotItemInput(
                item_kind="evidence",
                referenced_object_id=uuid4(),
                referenced_version=1,
                content_hash="c" * 64,
            ),
        ),
    )


@pytest.mark.asyncio
async def test_snapshot_is_idempotent_and_stores_only_minimized_projection(session) -> None:
    request = _request()
    service = ExperienceSourceSnapshotService(session)
    first = await service.create(request=request)
    duplicate = await service.create(request=request)
    snapshot = (await session.scalars(select(ExperienceSourceSnapshot))).one()
    items = (await session.scalars(select(ExperienceSourceSnapshotItem))).all()

    assert first.snapshot_id == duplicate.snapshot_id
    assert snapshot.snapshot_hash == first.snapshot_hash
    assert "raw_attachment" not in snapshot.minimized_projection
    assert len(items) == 1
