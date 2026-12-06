"""Governed, non-activating Document/OCR evaluation tools."""

from packages.evaluation.documents.parameter_sweep import (
    OcrCandidateSweepResult,
    OcrMetricSummary,
    OcrParameterCandidate,
    OcrParameterSweepError,
    OcrStagedEvaluationCallback,
    OcrSweepObservation,
    OcrSweepPhase,
    OcrTwoStageSweepPlan,
    OcrTwoStageSweepResult,
    apply_overrides,
    enumerate_candidates,
    run_parameter_sweep,
    run_two_stage_parameter_sweep,
    verify_two_stage_report_integrity,
)
from packages.goldset.documents.contracts import (
    DocumentOcrEvaluationConfiguration,
    DocumentOcrEvaluationReport,
)

__all__ = [
    "DocumentOcrEvaluationConfiguration",
    "DocumentOcrEvaluationReport",
    "OcrCandidateSweepResult",
    "OcrMetricSummary",
    "OcrParameterCandidate",
    "OcrParameterSweepError",
    "OcrSweepObservation",
    "OcrSweepPhase",
    "OcrStagedEvaluationCallback",
    "OcrTwoStageSweepPlan",
    "OcrTwoStageSweepResult",
    "apply_overrides",
    "enumerate_candidates",
    "run_parameter_sweep",
    "run_two_stage_parameter_sweep",
    "verify_two_stage_report_integrity",
]
