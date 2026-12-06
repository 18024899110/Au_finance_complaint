"""Governed, non-activating retrieval evaluation tools."""

from packages.evaluation.retrieval.authority import (
    AuthorityCandidateRejected,
    AuthorityRequest,
    CandidateReference,
    EvaluationAuthorityProjection,
)
from packages.evaluation.retrieval.milvus_candidate import (
    MilvusGoldSetCandidateAdapter,
    default_synthetic_request,
)
from packages.evaluation.retrieval.milvus_seed import (
    EvaluationCollectionConfig,
    EvaluationMilvusSafetyError,
    build_evaluation_index_params,
    build_evaluation_schema,
    provision_evaluation_collection,
    run_seed_sync,
    seed_evaluation_collection,
)
from packages.evaluation.retrieval.parameter_sweep import (
    OCR_PARAMETER_KEYS,
    RETRIEVAL_PARAMETER_KEYS,
    CandidateSweepResult,
    MetricSummary,
    ParameterCandidate,
    ParameterSweepError,
    StagedEvaluationCallback,
    SweepObservation,
    SweepPhase,
    TwoStageSweepPlan,
    TwoStageSweepResult,
    apply_overrides,
    enumerate_candidates,
    run_parameter_sweep,
    run_two_stage_parameter_sweep,
    split_parameter_space,
    verify_two_stage_report_integrity,
)
from packages.goldset.retrieval.contracts import (
    EvaluatedRetrievalConfiguration,
    RetrievalEvaluationReport,
)

__all__ = [
    "AuthorityCandidateRejected",
    "AuthorityRequest",
    "CandidateReference",
    "EvaluatedRetrievalConfiguration",
    "EvaluationAuthorityProjection",
    "RetrievalEvaluationReport",
    "EvaluationCollectionConfig",
    "EvaluationMilvusSafetyError",
    "build_evaluation_index_params",
    "build_evaluation_schema",
    "provision_evaluation_collection",
    "run_seed_sync",
    "seed_evaluation_collection",
    "MilvusGoldSetCandidateAdapter",
    "default_synthetic_request",
    "CandidateSweepResult",
    "MetricSummary",
    "ParameterCandidate",
    "ParameterSweepError",
    "OCR_PARAMETER_KEYS",
    "RETRIEVAL_PARAMETER_KEYS",
    "SweepObservation",
    "SweepPhase",
    "StagedEvaluationCallback",
    "TwoStageSweepPlan",
    "TwoStageSweepResult",
    "apply_overrides",
    "enumerate_candidates",
    "run_parameter_sweep",
    "run_two_stage_parameter_sweep",
    "split_parameter_space",
    "verify_two_stage_report_integrity",
]
