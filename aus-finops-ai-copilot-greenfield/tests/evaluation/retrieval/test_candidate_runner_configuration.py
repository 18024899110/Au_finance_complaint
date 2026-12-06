from __future__ import annotations

import inspect

from packages.evaluation.retrieval.candidate_runner import run_candidate


def test_candidate_runner_requires_explicit_embedding_configuration_version() -> None:
    parameter = inspect.signature(run_candidate).parameters["embedding_config_version"]
    assert parameter.default is inspect.Parameter.empty


def test_candidate_runner_requires_explicit_reranker_configuration_version() -> None:
    parameter = inspect.signature(run_candidate).parameters["reranker_config_version"]
    assert parameter.default is inspect.Parameter.empty
