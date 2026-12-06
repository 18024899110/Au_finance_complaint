"""Least-privilege provisioning for one evaluation-only Milvus candidate collection."""

from __future__ import annotations

from typing import Protocol

from packages.evaluation.retrieval.milvus_seed import (
    EvaluationCollectionConfig,
    EvaluationMilvusClient,
    provision_evaluation_collection,
)


class CandidateProvisioningClient(EvaluationMilvusClient, Protocol):
    def grant_privilege(
        self,
        role_name: str,
        object_type: str,
        privilege: str,
        object_name: str,
        db_name: str,
    ) -> object: ...


EVALUATION_ADMIN_ROLE = "milvus_evaluation_admin"
EVALUATION_READER_ROLE = "milvus_evaluation_reader"


def provision_candidate_collection(
    *,
    client: CandidateProvisioningClient,
    config: EvaluationCollectionConfig,
) -> bool:
    """Create one collection and grant only collection-scoped evaluation privileges."""
    if not config.collection_name.startswith("eval_retrieval_gold_"):
        raise ValueError("evaluation_collection_name_required")
    created = provision_evaluation_collection(client=client, config=config)
    if not created:
        return False
    for privilege in ("Upsert", "Flush", "GetFlushState", "Load", "GetLoadState", "GetLoadingProgress", "Query"):
        client.grant_privilege(
            EVALUATION_ADMIN_ROLE, "Collection", privilege, config.collection_name, "default"
        )
    for privilege in ("Query", "Search"):
        client.grant_privilege(
            EVALUATION_READER_ROLE, "Collection", privilege, config.collection_name, "default"
        )
    return True
