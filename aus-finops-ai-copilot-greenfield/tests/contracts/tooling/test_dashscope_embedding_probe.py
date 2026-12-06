from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pytest

from packages.retrieval.openai_compatible_embedding import EmbeddingProviderUnavailable
from scripts.evaluation.run_dashscope_embedding_probe import (
    SYNTHETIC_PROBE_TEXT,
    _fixed_baseline_protocol_hash,
    run_probe,
    write_private_result,
)

ROOT = Path(__file__).resolve().parents[3]
PROTOCOL = ROOT / "artifacts" / "evaluation" / "plan01-experiment-protocol-v2.json"


class _Provider:
    def __init__(self, *, failure: Exception | None = None) -> None:
        self.failure = failure
        self.calls = 0
        self.closed = False

    async def embed(self, *, text: str, config_version: str) -> tuple[float, ...]:
        self.calls += 1
        assert text == SYNTHETIC_PROBE_TEXT
        assert config_version == "plan01-fixed-baseline-v2-dashscope-embedding"
        if self.failure is not None:
            raise self.failure
        return (0.1,) * 1024

    async def aclose(self) -> None:
        self.closed = True


def test_fixed_baseline_protocol_chain_is_hash_bound() -> None:
    assert _fixed_baseline_protocol_hash(PROTOCOL) == "1572f45e9180ddec3d85455916dfee0b57471cd01f85f160fd7c70e9617a0c3e"


@pytest.mark.asyncio
async def test_probe_requires_explicit_network_confirmation() -> None:
    provider = _Provider()

    result = await run_probe(
        protocol_path=PROTOCOL,
        confirm_network=False,
        provider_factory=lambda _version, _dimension: provider,  # type: ignore[arg-type]
    )

    assert result.status == "not_run"
    assert result.reason_code == "network_confirmation_required"
    assert provider.calls == 0


@pytest.mark.asyncio
async def test_probe_is_content_free_non_activating_and_closes_provider() -> None:
    provider = _Provider()

    result = await run_probe(
        protocol_path=PROTOCOL,
        confirm_network=True,
        provider_factory=lambda _version, _dimension: provider,  # type: ignore[arg-type]
    )

    assert result.status == "passed"
    assert result.activation_eligible is False
    assert provider.calls == 1
    assert provider.closed is True
    assert SYNTHETIC_PROBE_TEXT not in json.dumps(asdict(result))


@pytest.mark.asyncio
async def test_probe_returns_a_safe_failure_code() -> None:
    provider = _Provider(failure=EmbeddingProviderUnavailable("embedding_provider_request_failed"))

    result = await run_probe(
        protocol_path=PROTOCOL,
        confirm_network=True,
        provider_factory=lambda _version, _dimension: provider,  # type: ignore[arg-type]
    )

    assert result.status == "failed"
    assert result.reason_code == "embedding_provider_request_failed"
    assert provider.closed is True


def test_private_result_excludes_probe_text_and_vector(tmp_path: Path) -> None:
    from scripts.evaluation.run_dashscope_embedding_probe import ProbeResult

    target = write_private_result(
        result=ProbeResult(
            status="passed",
            model="text-embedding-v4",
            dimension=1024,
            protocol_hash="a" * 64,
            elapsed_milliseconds=12,
            reason_code=None,
        ),
        output_dir=tmp_path,
    )

    content = target.read_text(encoding="utf-8")
    assert SYNTHETIC_PROBE_TEXT not in content
    assert "vector" not in content
