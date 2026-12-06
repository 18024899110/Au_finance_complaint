from datetime import UTC, date, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.official_source import (
    OfficialSnapshot,
    OfficialSnapshotLifecycleEvent,
    OfficialSnapshotLifecycleState,
    OfficialSourceAllowlist,
)
from apps.api.app.models.search_index import SearchIndexJob, SourceIndexManifest
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from apps.api.app.services.official_snapshot_service import (
    OfficialSnapshotConflict,
    OfficialSnapshotService,
)
from apps.api.app.services.source_index_planning_service import SourceIndexPlanningRequest
from packages.ingestion.parent_child_chunker import ChildChunk, ChunkSet, ParentChunk
from packages.policy_sources.snapshot_diff import SnapshotSectionHash, SnapshotStructure
from packages.schemas.attachment_types import ExtractionQuality
from packages.schemas.ownership_types import KnowledgeScopeKind
from packages.schemas.search_index_types import SearchCollectionFamily


def _reviewer() -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid4(),
        tenant_id=uuid4(),
        membership_id=uuid4(),
        roles=frozenset({HumanRole.COMPLIANCE_REVIEWER}),
        direct_permissions=frozenset(),
        correlation_id="official-snapshot-test",
    )


def _executor() -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.SERVICE_ACCOUNT,
        user_id=None,
        tenant_id=uuid4(),
        membership_id=None,
        roles=frozenset(),
        direct_permissions=frozenset({Permission.SEARCH_COLLECTION_EXECUTE_ACTIVATION.value}),
        correlation_id="official-snapshot-worker-test",
    )


def _chunks() -> ChunkSet:
    parent_id = uuid4()
    return ChunkSet(
        parents=(
            ParentChunk(
                chunk_id=parent_id,
                ordinal=1,
                canonical_text="Official parent",
                search_text="Official parent",
                token_count=2,
                first_page_number=1,
                last_page_number=1,
                locator={"page_number": 1},
                extraction_quality=ExtractionQuality.NORMAL,
            ),
        ),
        children=(
            ChildChunk(
                chunk_id=uuid4(),
                parent_chunk_id=parent_id,
                ordinal=1,
                canonical_text="Official child",
                search_text="Official child",
                token_count=2,
                first_page_number=1,
                last_page_number=1,
                locator={"page_number": 1},
                extraction_quality=ExtractionQuality.NORMAL,
            ),
        ),
    )


def _structure(content_hash: str) -> SnapshotStructure:
    return SnapshotStructure(
        sections=(SnapshotSectionHash(section_key="section-1", content_hash=content_hash),),
        effective_from=date(2026, 1, 1),
    )


async def _source_version(session: AsyncSession) -> tuple[UUID, UUID]:
    source_id = uuid4()
    session.add_all(
        (
            OfficialSourceAllowlist(
                source_id=source_id,
                authority="ASIC",
                jurisdiction="AU",
                lifecycle_status="active",
                version=1,
            ),
            EvidenceSource(
                source_id=source_id,
                scope_kind=KnowledgeScopeKind.PLATFORM.value,
                tenant_id=None,
                case_id=None,
                source_kind="official_regulator",
                source_role="official_regulator",
                lifecycle_status="active",
                created_by_type="system",
            ),
        )
    )
    await session.flush()
    version = EvidenceSourceVersion(
        source_id=source_id,
        scope_kind=KnowledgeScopeKind.PLATFORM.value,
        tenant_id=None,
        version_number=1,
        sanitized_storage_ref="sanitized/official.pdf",
        sanitized_checksum="a" * 64,
        processing_status="ready",
    )
    session.add(version)
    await session.commit()
    return source_id, version.source_version_id


def _index_request(source_id: UUID, source_version_id: UUID) -> SourceIndexPlanningRequest:
    return SourceIndexPlanningRequest(
        scope_kind=KnowledgeScopeKind.PLATFORM,
        tenant_id=None,
        case_id=None,
        attachment_id=None,
        source_id=source_id,
        source_version_id=source_version_id,
        chunks=_chunks(),
        collection_family=SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS,
        physical_collection="official_policy_chunks_v1",
        embedding_config_version="embedding-eval-v1",
        retrieval_config_version="retrieval-eval-v1",
        chunk_config_version="chunking-eval-v1",
    )


@pytest.mark.asyncio
async def test_changed_snapshot_requires_human_review_before_atomic_index_plan(session: AsyncSession) -> None:
    source_id, source_version_id = await _source_version(session)
    service = OfficialSnapshotService(session)
    snapshot = await service.register_changed_snapshot(
        source_id=source_id,
        source_version_id=source_version_id,
        effective_from=date(2026, 1, 1),
        effective_to=None,
        candidate_structure=_structure("a" * 64),
        previous_structure=None,
    )

    assert snapshot is not None
    assert snapshot.approval_status.value == "not_submitted"
    assert await session.scalar(select(func.count()).select_from(SearchIndexJob)) == 0
    await session.rollback()
    with pytest.raises(OfficialSnapshotConflict, match="index_request_required"):
        await service.decide_changed_snapshot(
            actor=_reviewer(),
            snapshot_id=snapshot.snapshot_id,
            decision="approve",
            reason="reviewed",
            expected_version=1,
        )

    approved = await service.decide_changed_snapshot(
        actor=_reviewer(),
        snapshot_id=snapshot.snapshot_id,
        decision="approve",
        reason="reviewed",
        expected_version=1,
        index_request=_index_request(source_id, source_version_id),
    )

    assert approved.approval_status.value == "approved"
    assert approved.activation_status.value == "pending_index"
    assert await session.scalar(select(func.count()).select_from(SearchIndexJob)) == 2
    assert await session.scalar(select(func.count()).select_from(OfficialSnapshotLifecycleEvent)) == 2


@pytest.mark.asyncio
async def test_snapshot_activation_requires_source_reconciliation_and_moves_source_pointer(
    session: AsyncSession,
) -> None:
    source_id, source_version_id = await _source_version(session)
    service = OfficialSnapshotService(session)
    snapshot = await service.register_changed_snapshot(
        source_id=source_id,
        source_version_id=source_version_id,
        effective_from=date(2026, 1, 1),
        effective_to=None,
        candidate_structure=_structure("a" * 64),
        previous_structure=None,
    )
    assert snapshot is not None
    await service.decide_changed_snapshot(
        actor=_reviewer(),
        snapshot_id=snapshot.snapshot_id,
        decision="approve",
        reason="reviewed",
        expected_version=1,
        index_request=_index_request(source_id, source_version_id),
    )
    manifest = await session.scalar(select(SourceIndexManifest))
    assert manifest is not None
    manifest_id = manifest.manifest_id
    await session.rollback()
    with pytest.raises(OfficialSnapshotConflict, match="reconciliation"):
        await service.activate_verified_snapshot(
            service_actor=_executor(),
            snapshot_id=snapshot.snapshot_id,
            reconciliation_id=manifest_id,
            expected_source_state_version=2,
        )

    manifest = await session.get(SourceIndexManifest, manifest_id)
    assert manifest is not None
    manifest.reconciliation_status = "complete"
    manifest.searchable_verified_count = manifest.expected_child_count
    manifest.proof_at = datetime.now(UTC)
    await session.commit()
    active = await service.activate_verified_snapshot(
        service_actor=_executor(),
        snapshot_id=snapshot.snapshot_id,
        reconciliation_id=manifest_id,
        expected_source_state_version=2,
    )

    source = await session.get(OfficialSourceAllowlist, source_id)
    state = await session.get(OfficialSnapshotLifecycleState, snapshot.snapshot_id)
    assert active.activation_status.value == "active"
    assert source is not None and source.current_snapshot_id == snapshot.snapshot_id
    assert source.pending_snapshot_id is None and source.version == 3
    assert state is not None and state.version == 3


@pytest.mark.asyncio
async def test_same_content_only_has_one_snapshot_and_receipt_replay_is_idempotent(
    session: AsyncSession,
) -> None:
    source_id, source_version_id = await _source_version(session)
    service = OfficialSnapshotService(session)
    receipt = await service.record_sync_receipt(
        source_id=source_id,
        source_config_version="allowlist-v1",
        requested_at=datetime.now(UTC),
        final_canonical_url="https://www.asic.gov.au/document.pdf",
        response_metadata={"status": 200},
        content_hash="a" * 64,
        result_kind="changed",
        safety_manifest_ref="manifest/1",
    )
    replay = await service.record_sync_receipt(
        source_id=source_id,
        source_config_version="allowlist-v1",
        requested_at=datetime.now(UTC),
        final_canonical_url="https://www.asic.gov.au/document.pdf",
        response_metadata={"status": 200},
        content_hash="a" * 64,
        result_kind="same_hash",
        safety_manifest_ref="manifest/1",
    )
    created = await service.register_changed_snapshot(
        source_id=source_id,
        source_version_id=source_version_id,
        effective_from=date(2026, 1, 1),
        effective_to=None,
        candidate_structure=_structure("a" * 64),
        previous_structure=None,
    )
    unchanged = await service.register_changed_snapshot(
        source_id=source_id,
        source_version_id=source_version_id,
        effective_from=date(2026, 1, 1),
        effective_to=None,
        candidate_structure=_structure("a" * 64),
        previous_structure=None,
    )

    assert receipt.receipt_id == replay.receipt_id
    assert created is not None
    assert unchanged is None
    assert await session.scalar(select(func.count()).select_from(OfficialSnapshot)) == 1
