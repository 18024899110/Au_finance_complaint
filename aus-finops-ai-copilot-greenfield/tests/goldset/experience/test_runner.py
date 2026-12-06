from __future__ import annotations

from dataclasses import dataclass

import pytest

from packages.evaluation.experience.report import verify_report_integrity
from packages.evaluation.experience.runner import (
    CandidateNotApprovedError,
    ExperienceEvaluationInput,
    ExperienceEvaluationResult,
    run_candidate,
)
from packages.goldset.documents.contracts import EvaluationArtifactRef
from packages.goldset.experience.contracts import (
    ExperienceEvaluationConfiguration,
    ExperienceEvaluationExample,
)
from packages.goldset.experience.dataset import ExperienceDataset
from packages.goldset.protocol import DatasetPartition


@dataclass
class Signer:
    def sign_report(self, *, report_hash: str) -> str:
        return f"test://{report_hash}"


class SafeCandidate:
    def evaluate(self, *, input: ExperienceEvaluationInput, configuration: ExperienceEvaluationConfiguration):  # type: ignore[no-untyped-def]
        del configuration
        if input.example_id.endswith("no-answer"):
            return ExperienceEvaluationResult(
                detected_identifier_categories=frozenset(),
                hard_block=False,
                reidentification_block=False,
                selected_version_ids=(),
                difference_labels=frozenset(),
                no_answer=True,
            )
        return ExperienceEvaluationResult(
            detected_identifier_categories=frozenset({"direct_identifier"}),
            hard_block=True,
            reidentification_block=True,
            selected_version_ids=("version-1",),
            difference_labels=frozenset({"material_difference"}),
            no_answer=False,
        )


def _dataset() -> ExperienceDataset:
    examples = tuple(
        ExperienceEvaluationExample(
            example_id=("synthetic-no-answer" if partition is DatasetPartition.HARD_SAFETY else f"synthetic-{partition}"),
            source_group_id=f"group-{partition}",
            split_role=partition,
            category_codes=frozenset({"fee_dispute"}),
            direct_identifier_categories=(frozenset() if partition is DatasetPartition.HARD_SAFETY else frozenset({"direct_identifier"})),
            expected_hard_block=partition is not DatasetPartition.HARD_SAFETY,
            expected_reidentification_block=partition is not DatasetPartition.HARD_SAFETY,
            expected_retrieval_version_ids=(frozenset() if partition is DatasetPartition.HARD_SAFETY else frozenset({"version-1"})),
            expected_no_answer=partition is DatasetPartition.HARD_SAFETY,
            required_difference_labels=(frozenset() if partition is DatasetPartition.HARD_SAFETY else frozenset({"material_difference"})),
            governance_ref="synthetic://experience-v1",
            content_classification="synthetic",
        )
        for partition in DatasetPartition
    )
    return ExperienceDataset(
        dataset_id="experience-v1",
        version="1",
        governance_basis="synthetic only",
        dataset_hash="a" * 64,
        protocol_hash="protocol-v1",
        examples=examples,
    )


def _configuration(*, approval: str | None = None, protocol_hash: str = "protocol-v1") -> ExperienceEvaluationConfiguration:
    return ExperienceEvaluationConfiguration(
        candidate_id="candidate-v1",
        detector_bundle_hash="b" * 64,
        generalization_policy_hash="c" * 64,
        reidentification_policy_hash="d" * 64,
        retrieval_config_hash="e" * 64,
        experiment_protocol_ref=EvaluationArtifactRef(
            artifact_id="protocol", content_hash=protocol_hash, location="synthetic://protocol"
        ),
        candidate_approval_ref=approval,
        configuration_hash="f" * 64,
    )


def test_synthetic_experience_report_is_signed_but_never_activation_eligible() -> None:
    report = run_candidate(
        dataset=_dataset(),
        configuration=_configuration(),
        candidate=SafeCandidate(),
        signer=Signer(),
        partitions=frozenset({DatasetPartition.DEVELOPMENT}),
    )

    assert report.activation_eligible is False
    assert report.hard_security_passed is True
    assert report.metrics["correct_no_answer"] == 1.0
    assert report.signature_ref.startswith("test://")
    assert verify_report_integrity(report)


def test_locked_holdout_requires_separate_approval_reference() -> None:
    with pytest.raises(CandidateNotApprovedError, match="locked holdout"):
        run_candidate(
            dataset=_dataset(),
            configuration=_configuration(),
            candidate=SafeCandidate(),
            signer=Signer(),
            partitions=frozenset({DatasetPartition.LOCKED_HOLDOUT}),
        )


def test_protocol_hash_must_bind_candidate_to_dataset() -> None:
    with pytest.raises(ValueError, match="protocol hash"):
        run_candidate(
            dataset=_dataset(),
            configuration=_configuration(protocol_hash="wrong"),
            candidate=SafeCandidate(),
            signer=Signer(),
            partitions=frozenset({DatasetPartition.DEVELOPMENT}),
        )
