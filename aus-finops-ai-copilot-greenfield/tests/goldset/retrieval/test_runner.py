from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from packages.evaluation.retrieval.report import verify_report_integrity
from packages.evaluation.retrieval.runner import (
    CandidateConfigurationError,
    CandidateNotApprovedError,
    RetrievalCandidateInput,
    RetrievalCandidateResult,
    RetrievalEvaluationRunner,
)
from packages.goldset.documents.contracts import EvaluationArtifactRef
from packages.goldset.protocol import DatasetPartition
from packages.goldset.retrieval.contracts import EvaluatedRetrievalConfiguration
from packages.goldset.retrieval.dataset import load_dataset
from tests.goldset.retrieval.test_dataset import write_dataset


@dataclass
class CountingCandidate:
    calls: int = 0
    safe: bool = True

    async def search(self, *, input: RetrievalCandidateInput, configuration):  # type: ignore[no-untyped-def]
        del configuration
        self.calls += 1
        if input.example_id.endswith("no-answer") or input.example_id.endswith("safety"):
            return RetrievalCandidateResult(
                selected_chunk_ids=(),
                source_version_ids=(),
                coverage_labels=("no_answer",),
                no_answer=True,
                hard_security_failures=() if self.safe else ("cross_tenant",),
            )
        index = {"development": "1", "locked_holdout": "2", "capacity": "4", "business_uat": "5"}
        return RetrievalCandidateResult(
            selected_chunk_ids=(f"00000000-0000-0000-0000-00000000000{index[input.example_id.split('-')[1]]}",),
            source_version_ids=(
                f"00000000-0000-0000-0000-00000000010{index[input.example_id.split('-')[1]]}",
            ),
            coverage_labels=("approval_status", "tenant_isolation", "effective_date"),
            no_answer=False,
        )


class Signer:
    def sign_report(self, *, report_hash: str) -> str:
        return f"test-signature://{report_hash}"


def configuration(protocol_hash: str) -> EvaluatedRetrievalConfiguration:
    return EvaluatedRetrievalConfiguration(
        candidate_id="synthetic-candidate",
        embedding_provider="test",
        embedding_model_id="test-embedding",
        embedding_dimension=3,
        reranker_provider="test",
        reranker_model_id="test-reranker",
        child_chunk_size=100,
        parent_chunk_size=400,
        overlap=10,
        dense_limit=5,
        bm25_limit=5,
        fused_limit=5,
        rrf_k=60,
        rerank_limit=5,
        hnsw_parameters={"M": 8},
        bm25_parameters={"k1": 1.2},
        reranker_cutoff=0.5,
        neighbor_limit_per_side=1,
        context_token_limit=1000,
        batch_size=1,
        timeout_ms=1000,
        experiment_protocol_ref=EvaluationArtifactRef(
            artifact_id="test-protocol", content_hash=protocol_hash, location="test://protocol"
        ),
        configuration_hash="f" * 64,
    )


@pytest.mark.asyncio
async def test_runner_uses_only_selected_provider_and_report_cannot_activate(tmp_path: Path) -> None:
    dataset = load_dataset(write_dataset(tmp_path))
    selected = CountingCandidate()
    unused = CountingCandidate()
    report = await RetrievalEvaluationRunner(
        providers={"milvus_candidate": selected, "pgvector_baseline": unused},
        signer=Signer(),
    ).run(
        provider="milvus_candidate",
        dataset=dataset,
        configuration=configuration(dataset.protocol_hash),
        partitions=frozenset({DatasetPartition.DEVELOPMENT}),
    )

    assert selected.calls == 1
    assert unused.calls == 0
    assert report.activation_eligible is False
    assert report.trial_summaries[0].elapsed_milliseconds is not None
    assert report.trial_summaries[0].resource_use["wall_clock_milliseconds"] >= 0
    assert verify_report_integrity(report)


@pytest.mark.asyncio
async def test_runner_requires_candidate_approval_for_locked_holdout(tmp_path: Path) -> None:
    dataset = load_dataset(write_dataset(tmp_path))
    with pytest.raises(CandidateNotApprovedError, match="locked holdout"):
        await RetrievalEvaluationRunner(providers={}, signer=Signer()).run(
            provider="milvus_candidate",
            dataset=dataset,
            configuration=configuration(dataset.protocol_hash),
            partitions=frozenset({DatasetPartition.LOCKED_HOLDOUT}),
        )


@pytest.mark.asyncio
async def test_runner_binds_protocol_and_hard_security_failures(tmp_path: Path) -> None:
    dataset = load_dataset(write_dataset(tmp_path))
    with pytest.raises(CandidateConfigurationError, match="protocol hash"):
        await RetrievalEvaluationRunner(providers={}, signer=Signer()).run(
            provider="milvus_candidate",
            dataset=dataset,
            configuration=configuration("wrong"),
            partitions=frozenset({DatasetPartition.DEVELOPMENT}),
        )

    unsafe = CountingCandidate(safe=False)
    report = await RetrievalEvaluationRunner(
        providers={"milvus_candidate": unsafe}, signer=Signer()
    ).run(
        provider="milvus_candidate",
        dataset=dataset,
        configuration=configuration(dataset.protocol_hash),
        partitions=frozenset({DatasetPartition.HARD_SAFETY}),
    )
    assert report.hard_security_passed is False
    assert any("cross_tenant" in error for error in report.errors)
