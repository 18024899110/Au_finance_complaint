import pytest
from pydantic import ValidationError

from packages.evaluation.protocol.contracts import EvaluationArtifactRef, TrialSummary


def test_artifact_hash_requires_sha256() -> None:
    with pytest.raises(ValidationError):
        EvaluationArtifactRef(artifact_id="candidate-space", sha256="invalid")


def test_trial_summary_rejects_negative_counts() -> None:
    with pytest.raises(ValidationError):
        TrialSummary(metric_id="quality", slice_id="overall", sample_count=-1, estimate=0.8, error_count=0, missing_row_count=0)
