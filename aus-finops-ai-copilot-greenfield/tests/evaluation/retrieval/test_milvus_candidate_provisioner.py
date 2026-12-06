from packages.evaluation.retrieval.milvus_candidate_provisioner import (
    provision_candidate_collection,
)
from packages.evaluation.retrieval.milvus_seed import EvaluationCollectionConfig


class _Client:
    def __init__(self) -> None:
        self.collections: set[str] = set()
        self.grants: list[tuple[str, str]] = []

    def has_collection(self, collection_name: str) -> bool:
        return collection_name in self.collections

    def create_collection(self, **kwargs: object) -> None:
        self.collections.add(str(kwargs["collection_name"]))

    def grant_privilege(self, role_name: str, object_type: str, privilege: str, object_name: str, db_name: str) -> None:
        self.grants.append((role_name, privilege))


def _config() -> EvaluationCollectionConfig:
    return EvaluationCollectionConfig(
        collection_name="eval_retrieval_gold_v7_test",
        dense_dimension=4,
        hnsw_m=16,
        hnsw_ef_construction=100,
        sparse_drop_ratio_build=0.2,
        embedding_config_version="test",
        retrieval_config_version="test",
    )


def test_provision_grants_only_collection_scoped_evaluation_permissions() -> None:
    client = _Client()
    assert provision_candidate_collection(client=client, config=_config()) is True
    assert len(client.grants) == 9
    assert all(role in {"milvus_evaluation_admin", "milvus_evaluation_reader"} for role, _ in client.grants)
    assert provision_candidate_collection(client=client, config=_config()) is False
