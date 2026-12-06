from uuid import uuid4

import pytest

from apps.api.app.models.retrieval_bundle import RetrievalBundle
from apps.api.app.repositories.retrieval_bundle_repository import (
    RetrievalBundleRepository,
    RetrievalBundleStateError,
)
from packages.schemas.retrieval_types import RetrievalPurpose


@pytest.mark.asyncio
async def test_non_policy_bundle_cannot_be_bound_to_a_policy_issue(session) -> None:
    repository = RetrievalBundleRepository(session)
    with pytest.raises(RetrievalBundleStateError, match="only a Policy Bundle"):
        await repository.create(
            RetrievalBundle(
                tenant_id=uuid4(),
                case_id=uuid4(),
                run_id=uuid4(),
                turn_id=uuid4(),
                policy_issue_id=uuid4(),
                purpose=RetrievalPurpose.CASE_QA.value,
                input_fingerprint="i" * 64,
                fingerprint_key_version="key-v1",
                request_signature="s" * 64,
                authorization_policy_version="policy-v1",
                logical_collections={"case_attachment": "case_attachment_chunks"},
                physical_collections={},
                health_snapshot={},
                embedding_config_version="embedding-v1",
                retrieval_config_version="retrieval-v1",
            )
        )


@pytest.mark.asyncio
async def test_policy_bundle_requires_issue_binding(session) -> None:
    repository = RetrievalBundleRepository(session)
    with pytest.raises(RetrievalBundleStateError, match="requires its issue ID"):
        await repository.create(
            RetrievalBundle(
                tenant_id=uuid4(),
                case_id=uuid4(),
                run_id=uuid4(),
                turn_id=uuid4(),
                purpose=RetrievalPurpose.POLICY_ISSUE.value,
                input_fingerprint="i" * 64,
                fingerprint_key_version="key-v1",
                request_signature="s" * 64,
                authorization_policy_version="policy-v1",
                logical_collections={"tenant_policy": "tenant_policy_chunks"},
                physical_collections={},
                health_snapshot={},
                embedding_config_version="embedding-v1",
                retrieval_config_version="retrieval-v1",
            )
        )
