from dataclasses import replace

import pytest

from packages.goldset.protocol import (
    DatasetManifest,
    DatasetPartition,
    ExperimentProtocol,
    ProtocolValidationError,
    validate_protocol,
)


def protocol(*, deterministic: bool = True) -> ExperimentProtocol:
    datasets = tuple(
        DatasetManifest(
            partition=partition,
            version="v1",
            governance_basis="approved synthetic test data",
            source_groups=frozenset({partition.value}),
            file_hash=f"hash-{partition.value}",
            random_seed=1,
            approval_expires_at="2027-01-01T00:00:00Z",
        )
        for partition in DatasetPartition
    )
    return ExperimentProtocol(
        protocol_version="1",
        capability="retrieval",
        parameter_keys=("candidate_parameter",),
        candidate_space={"candidate_parameter": ("candidate-a", "candidate-b")},
        primary_metrics=("quality",),
        secondary_metrics=("cost",),
        hard_safety_gates=("tenant_isolation",),
        business_slices=("complaint_type",),
        stopping_rule="stop on a hard safety failure",
        tie_break_rule="prefer lower cost after all gates pass",
        approver_role="knowledge_manager",
        datasets=datasets,
        deterministic=deterministic,
        repetition_plan=None if deterministic else "five repetitions with confidence interval",
        latency_plan="measure cold and warm paths with registered load shape",
    )


def test_complete_protocol_is_valid() -> None:
    validate_protocol(protocol())


def test_protocol_rejects_source_group_leakage() -> None:
    value = protocol()
    leaking_manifests = list(value.datasets)
    leaking_manifests[1] = replace(
        leaking_manifests[1], source_groups=frozenset({"development"})
    )
    with pytest.raises(ProtocolValidationError, match="cannot span"):
        validate_protocol(replace(value, datasets=tuple(leaking_manifests)))


def test_nondeterministic_protocol_requires_repetition_plan() -> None:
    value = protocol(deterministic=False)
    with pytest.raises(ProtocolValidationError, match="repetition"):
        validate_protocol(replace(value, repetition_plan=None))
