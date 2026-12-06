from uuid import UUID, uuid4

import pytest

from apps.api.app.models.historical_experience import (
    ExperienceChunk,
    ExperienceVersionLifecycleState,
)
from apps.milvus_worker.experience_projection_builder import (
    ExperienceProjectionUnavailable,
    build_experience_projection,
)


def _inputs() -> tuple[UUID, UUID, ExperienceChunk, ExperienceVersionLifecycleState]:
    tenant_id, experience_id, version_id = uuid4(), uuid4(), uuid4()
    parent_id, child_id = uuid4(), uuid4()
    chunk = ExperienceChunk(
        chunk_id=child_id,
        tenant_id=tenant_id,
        version_id=version_id,
        parent_chunk_id=parent_id,
        chunk_kind="child",
        ordinal=1,
        sanitized_text="generalized fee decision",
        content_hash="a" * 64,
        chunk_config_version="experience-chunk-eval-v1",
    )
    lifecycle = ExperienceVersionLifecycleState(
        version_id=version_id,
        experience_id=experience_id,
        tenant_id=tenant_id,
        lifecycle_status="indexing_pending",
        privacy_assessment_id=uuid4(),
        privacy_approval_id=uuid4(),
        knowledge_approval_id=uuid4(),
    )
    return tenant_id, experience_id, chunk, lifecycle


def test_experience_projection_excludes_source_case_and_uses_deterministic_identity() -> None:
    tenant_id, experience_id, chunk, lifecycle = _inputs()
    projection = build_experience_projection(
        chunk=chunk,
        tenant_id=tenant_id,
        experience_id=experience_id,
        lifecycle=lifecycle,
        embedding_config_version="embedding-eval-v1",
        retrieval_config_version="retrieval-eval-v1",
        processing_config_version="embedding-eval-v1:retrieval-eval-v1",
    )
    duplicate = build_experience_projection(
        chunk=chunk,
        tenant_id=tenant_id,
        experience_id=experience_id,
        lifecycle=lifecycle,
        embedding_config_version="embedding-eval-v1",
        retrieval_config_version="retrieval-eval-v1",
        processing_config_version="embedding-eval-v1:retrieval-eval-v1",
    )

    assert projection.entity_id == duplicate.entity_id
    assert projection.to_milvus_record()["authoritative_chunk_id"] == str(chunk.chunk_id)
    assert "case_id" not in projection.to_milvus_record()
    assert "source_case_relation_ref" not in projection.to_milvus_record()


def test_experience_projection_requires_both_human_approvals() -> None:
    tenant_id, experience_id, chunk, lifecycle = _inputs()
    lifecycle.knowledge_approval_id = None

    with pytest.raises(ExperienceProjectionUnavailable, match="approvals_missing"):
        build_experience_projection(
            chunk=chunk,
            tenant_id=tenant_id,
            experience_id=experience_id,
            lifecycle=lifecycle,
            embedding_config_version="embedding-eval-v1",
            retrieval_config_version="retrieval-eval-v1",
            processing_config_version="embedding-eval-v1:retrieval-eval-v1",
        )
