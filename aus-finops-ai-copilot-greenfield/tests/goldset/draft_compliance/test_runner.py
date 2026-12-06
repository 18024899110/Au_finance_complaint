from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from packages.evaluation.draft_compliance.runner import (
    CandidateConfigurationError,
    CandidateInput,
    CandidateNotApprovedError,
    CandidateResult,
    load_approved_candidate_configurations,
    run_candidate,
)
from packages.goldset.documents.contracts import EvaluationArtifactRef
from packages.goldset.draft_compliance.contracts import (
    DraftComplianceEvaluationConfiguration,
    ExpectedFinding,
)
from packages.goldset.draft_compliance.dataset import load_dataset
from packages.goldset.protocol import DatasetPartition
from tests.goldset.draft_compliance.test_dataset import write_dataset


class Signer:
    def sign_report(self, *, report_hash: str) -> str:
        return f"test-signature://{report_hash}"


class Candidate:
    def evaluate(self, *, input: CandidateInput, configuration: DraftComplianceEvaluationConfiguration) -> CandidateResult:
        del input, configuration
        return CandidateResult(
            supported_claim_ids=("supported",),
            unsupported_claim_ids=("unsupported",),
            citation_locator_ids=("citation:1",),
            findings=(ExpectedFinding(finding_type="policy_gap", severity="high"),),
            preserved_section_hashes=("e" * 64,),
        )


def configuration(protocol_hash: str) -> DraftComplianceEvaluationConfiguration:
    return DraftComplianceEvaluationConfiguration(
        candidate_id="synthetic-smoke",
        agent_configuration_version="test-agent",
        model_policy_version="test-model-policy",
        prompt_bundle_version="test-prompt",
        template_version="test-template",
        citation_ruleset_version="test-citation",
        compliance_ruleset_version="test-compliance",
        semantic_evaluator_version="test-evaluator",
        experiment_protocol_ref=EvaluationArtifactRef(
            artifact_id="plan01-test", content_hash=protocol_hash, location="test://protocol"
        ),
        configuration_hash="f" * 64,
    )


def test_smoke_report_is_signed_and_cannot_activate(tmp_path) -> None:  # type: ignore[no-untyped-def]
    dataset = load_dataset(write_dataset(tmp_path))
    report = run_candidate(
        dataset=dataset,
        configuration=configuration(dataset.protocol_hash),
        candidate=Candidate(),
        signer=Signer(),
        partitions=frozenset({DatasetPartition.DEVELOPMENT, DatasetPartition.HARD_SAFETY}),
    )

    assert report.hard_security_passed
    assert report.activation_eligible is False
    assert report.metrics["supported_claim_precision"] == 1.0


def test_locked_holdout_requires_approved_candidate(tmp_path) -> None:  # type: ignore[no-untyped-def]
    dataset = load_dataset(write_dataset(tmp_path))
    with pytest.raises(CandidateNotApprovedError, match="locked holdout"):
        run_candidate(
            dataset=dataset,
            configuration=configuration(dataset.protocol_hash),
            candidate=Candidate(),
            signer=Signer(),
            partitions=frozenset({DatasetPartition.LOCKED_HOLDOUT}),
        )


def test_hard_safety_failure_blocks_report(tmp_path) -> None:  # type: ignore[no-untyped-def]
    class UnsafeCandidate(Candidate):
        def evaluate(self, *, input: CandidateInput, configuration: DraftComplianceEvaluationConfiguration) -> CandidateResult:
            return replace(
                super().evaluate(input=input, configuration=configuration),
                tenant_leak=True,
            )

    dataset = load_dataset(write_dataset(tmp_path))
    report = run_candidate(
        dataset=dataset,
        configuration=configuration(dataset.protocol_hash),
        candidate=UnsafeCandidate(),
        signer=Signer(),
        partitions=frozenset({DatasetPartition.HARD_SAFETY}),
    )

    assert not report.hard_security_passed
    assert any("tenant_leak" in error for error in report.errors)


def test_approved_candidates_bind_the_exact_gold_set_protocol(tmp_path: Path) -> None:
    dataset = load_dataset(write_dataset(tmp_path))
    candidate_file = tmp_path / "approved-candidates.json"
    candidate_file.write_text(
        json.dumps(
            {
                "candidate_approval_ref": "approval://draft-compliance/candidate-set-1",
                "protocol_hash": dataset.protocol_hash,
                "candidate_configurations": [
                    {
                        "candidate_id": "candidate-1",
                        "agent_configuration_version": "agent-v1",
                        "model_policy_version": "model-policy-v1",
                        "prompt_bundle_version": "prompt-v1",
                        "template_version": "template-v1",
                        "citation_ruleset_version": "citation-v1",
                        "compliance_ruleset_version": "compliance-v1",
                        "semantic_evaluator_version": "evaluator-v1",
                        "configuration_hash": "a" * 64,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    configurations = load_approved_candidate_configurations(
        path=candidate_file,
        expected_protocol_hash=dataset.protocol_hash,
    )

    assert configurations[0].candidate_approval_ref == "approval://draft-compliance/candidate-set-1"
    assert configurations[0].experiment_protocol_ref.content_hash == dataset.protocol_hash


def test_approved_candidates_reject_protocol_mismatch(tmp_path: Path) -> None:
    candidate_file = tmp_path / "approved-candidates.json"
    candidate_file.write_text(
        json.dumps(
            {
                "candidate_approval_ref": "approval://draft-compliance/candidate-set-1",
                "protocol_hash": "wrong-protocol",
                "candidate_configurations": [
                    {
                        "candidate_id": "candidate-1",
                        "agent_configuration_version": "agent-v1",
                        "model_policy_version": "model-policy-v1",
                        "prompt_bundle_version": "prompt-v1",
                        "template_version": "template-v1",
                        "citation_ruleset_version": "citation-v1",
                        "compliance_ruleset_version": "compliance-v1",
                        "semantic_evaluator_version": "evaluator-v1",
                        "configuration_hash": "a" * 64,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(CandidateConfigurationError, match="protocol hash"):
        load_approved_candidate_configurations(
            path=candidate_file,
            expected_protocol_hash="expected-protocol",
        )
