import json

from packages.evaluation.protocol.contracts import (
    CandidateSelectionPolicy,
    DatasetSplitRole,
    EvaluationArtifactRef,
    ExperimentDatasetManifest,
    ExperimentProtocol,
    HumanLabelingPolicy,
    LatencyMeasurementPolicy,
    TrialPolicy,
)
from packages.evaluation.protocol.validation import (
    canonical_model_hash,
    load_protocol,
    validate_experiment_protocol,
)


def _ref(name: str) -> EvaluationArtifactRef:
    return EvaluationArtifactRef(artifact_id=name, sha256="a" * 64)


def _dataset() -> ExperimentDatasetManifest:
    value = ExperimentDatasetManifest(
        dataset_id="goldset", dataset_version="v1", manifest_hash="0" * 64,
        source_grouping_level="case",
        split_group_hashes={role: (role.value,) for role in DatasetSplitRole},
        governance_refs=(_ref("governance"),),
    )
    return value.model_copy(update={"manifest_hash": canonical_model_hash(value, "manifest_hash")})


def test_protocol_and_dataset_hashes_validate() -> None:
    dataset = _dataset()
    value = ExperimentProtocol(
        protocol_version="plan01-v1", protocol_hash="0" * 64,
        parameter_keys=("retrieval.rrf_k",), approved_candidate_space_ref=_ref("candidates"),
        split_manifest_ref=EvaluationArtifactRef(artifact_id=dataset.dataset_id, sha256=dataset.manifest_hash),
        grouping_keys=("case_id",), primary_metrics=("quality",), secondary_metrics=("latency",),
        required_slices=("partition",), hard_gate_ids=("tenant_isolation",),
        trial_policy=TrialPolicy(deterministic=True, pilot_variance_ref=None, repetitions=1, seeds=(7,), sampling_parameters={}, summary_statistics=("mean",), confidence_interval_method=None),
        latency_policy=LatencyMeasurementPolicy(warmup_runs=1, measured_runs=1, measure_cold_path=True, measure_warm_path=True, workload_shape_ref=_ref("workload"), resource_ceiling_ref=_ref("resources"), stop_conditions=("resource_limit",), invalid_run_reason_codes=("dependency_unavailable",)),
        labeling_policy=HumanLabelingPolicy(rubric_ref=_ref("rubric"), required_labeler_roles=("compliance_reviewer",), independent_judgment_required=True, adjudication_policy_ref=_ref("adjudication"), agreement_metric="cohen_kappa"),
        selection_policy=CandidateSelectionPolicy(stopping_rule="registered", eligibility_gate_ids=("quality",), tie_break_order=("quality",), pareto_dimensions=("quality",), rejection_reason_codes=("hard_gate_failed",)),
    )
    value = value.model_copy(update={"protocol_hash": canonical_model_hash(value, "protocol_hash")})
    assert validate_experiment_protocol(value, dataset) == ()


def test_protocol_loader_rejects_tampered_hash(tmp_path) -> None:  # type: ignore[no-untyped-def]
    payload = {"protocol_version": "v1", "protocol_hash": "0" * 64}
    path = tmp_path / "protocol.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    try:
        load_protocol(path)
    except ValueError as error:
        assert str(error) == "invalid_experiment_protocol"
    else:
        raise AssertionError("invalid protocol must fail closed")
