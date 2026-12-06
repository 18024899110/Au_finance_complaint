from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path

import pytest

from packages.retrieval.openai_embedding import EmbeddingProviderUnavailable
from scripts.evaluation.run_openai_embedding_probe import (
    SYNTHETIC_PROBE_TEXT,
    load_local_provider_environment,
    run_probe,
    write_private_result,
)

ROOT = Path(__file__).resolve().parents[3]
PROTOCOL = ROOT / "artifacts" / "evaluation" / "plan01-experiment-protocol-v1.json"


class _Provider:
    def __init__(self, *, failure: Exception | None = None) -> None:
        self.failure = failure
        self.calls = 0
        self.closed = False

    async def embed(self, *, text: str, config_version: str) -> tuple[float, ...]:
        self.calls += 1
        assert text == SYNTHETIC_PROBE_TEXT
        assert config_version == "plan01-embedding-probe-d1024"
        if self.failure is not None:
            raise self.failure
        return (0.1,) * 1024

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_probe_requires_explicit_network_confirmation() -> None:
    provider = _Provider()

    result = await run_probe(
        dimension=1024,
        protocol_path=PROTOCOL,
        confirm_network=False,
        provider_factory=lambda _version, _dimension: provider,  # type: ignore[arg-type]
    )

    assert result.status == "not_run"
    assert result.reason_code == "network_confirmation_required"
    assert provider.calls == 0
    assert provider.closed is False


@pytest.mark.asyncio
async def test_probe_is_content_free_and_non_activating() -> None:
    provider = _Provider()

    result = await run_probe(
        dimension=1024,
        protocol_path=PROTOCOL,
        confirm_network=True,
        provider_factory=lambda _version, _dimension: provider,  # type: ignore[arg-type]
    )

    assert result.status == "passed"
    assert result.activation_eligible is False
    assert result.dimension == 1024
    assert provider.calls == 1
    assert provider.closed is True
    assert SYNTHETIC_PROBE_TEXT not in json.dumps(asdict(result))


@pytest.mark.asyncio
async def test_probe_returns_safe_failure_code_and_closes_provider() -> None:
    provider = _Provider(
        failure=EmbeddingProviderUnavailable("embedding_provider_request_failed")
    )

    result = await run_probe(
        dimension=1024,
        protocol_path=PROTOCOL,
        confirm_network=True,
        provider_factory=lambda _version, _dimension: provider,  # type: ignore[arg-type]
    )

    assert result.status == "failed"
    assert result.reason_code == "embedding_provider_request_failed"
    assert provider.closed is True


def test_private_result_does_not_contain_probe_text_or_vectors(tmp_path: Path) -> None:
    from scripts.evaluation.run_openai_embedding_probe import ProbeResult

    path = write_private_result(
        result=ProbeResult(
            status="passed",
            model="text-embedding-3-large",
            dimension=1024,
            protocol_hash="a" * 64,
            elapsed_milliseconds=12,
            reason_code=None,
        ),
        output_dir=tmp_path,
    )

    text = path.read_text(encoding="utf-8")
    assert SYNTHETIC_PROBE_TEXT not in text
    assert "embedding" not in json.loads(text).get("vector", "")


def test_local_environment_loader_only_reads_provider_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    environment = tmp_path / ".env"
    environment.write_text(
        "OPENAI_API_KEY=private-key\nOPENAI_BASE_URL=https://relay.example.test/v1\nIGNORED=value\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("IGNORED", raising=False)

    load_local_provider_environment(environment)

    assert os.environ["OPENAI_API_KEY"] == "private-key"
    assert os.environ["OPENAI_BASE_URL"] == "https://relay.example.test/v1"
    assert "IGNORED" not in os.environ
