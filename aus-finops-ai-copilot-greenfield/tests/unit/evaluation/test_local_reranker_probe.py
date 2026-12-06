import asyncio
import json
from pathlib import Path

from packages.retrieval.reranker import BGE_RERANKER_V2_M3, SelfHostedBgeReranker
from scripts.evaluation.run_local_reranker_probe import (
    PROJECT_ROOT,
    fixed_baseline_protocol_hash,
    run_probe,
    write_private_result,
)


class _Runtime:
    def score_pairs(self, pairs: object, *, batch_size: int) -> tuple[float, float]:
        return (0.9, 0.1)


def _protocol_path() -> Path:
    return PROJECT_ROOT / "artifacts/evaluation/plan01-experiment-protocol-v2.json"


def _provider_factory(configuration_version: str) -> SelfHostedBgeReranker:
    return SelfHostedBgeReranker(
        model_id=BGE_RERANKER_V2_M3,
        configuration_version=configuration_version,
        runtime=_Runtime(),
    )


def test_validates_the_fixed_baseline_protocol() -> None:
    assert fixed_baseline_protocol_hash(_protocol_path()) == (
        "1572f45e9180ddec3d85455916dfee0b57471cd01f85f160fd7c70e9617a0c3e"
    )


def test_requires_explicit_confirmation_before_loading_a_local_model() -> None:
    result = asyncio.run(
        run_probe(
            protocol_path=_protocol_path(),
            confirm_local_model=False,
            provider_factory=_provider_factory,
        )
    )

    assert result.status == "not_run"
    assert result.reason_code == "local_model_confirmation_required"


def test_runs_only_synthetic_candidates_and_writes_a_private_result(tmp_path: Path) -> None:
    result = asyncio.run(
        run_probe(
            protocol_path=_protocol_path(),
            confirm_local_model=True,
            provider_factory=_provider_factory,
        )
    )
    target = write_private_result(result=result, output_dir=tmp_path)

    assert result.status == "passed"
    assert result.activation_eligible is False
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["model"] == BGE_RERANKER_V2_M3
    assert "synthetic policy" not in target.read_text(encoding="utf-8")
