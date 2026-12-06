from typing import Any

import pytest

from packages.retrieval.dashscope_embedding import (
    DASHSCOPE_TEXT_EMBEDDING_V4,
    DashScopeEmbeddingProvider,
)
from packages.retrieval.openai_compatible_embedding import EmbeddingProviderUnavailable


class _Response:
    def __init__(self, *, status_code: int, payload: object) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> object:
        return self._payload


class _Client:
    def __init__(self, response: _Response | Exception) -> None:
        self.response = response
        self.call: dict[str, Any] | None = None

    async def post(self, url: str, **kwargs: Any) -> _Response:
        self.call = {"url": url, **kwargs}
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _provider(client: _Client) -> DashScopeEmbeddingProvider:
    return DashScopeEmbeddingProvider(
        api_key="local-test-key",
        configuration_version="dashscope-baseline-v2",
        expected_dimension=1024,
        request_timeout_seconds=3.5,
        client=client,
        base_url="https://workspace.example.test/compatible-mode/v1",
    )


@pytest.mark.asyncio
async def test_requests_the_fixed_dashscope_baseline_model() -> None:
    client = _Client(_Response(status_code=200, payload={"data": [{"embedding": [0.1] * 1024}]}))

    vector = await _provider(client).embed(
        text="synthetic evaluation input", config_version="dashscope-baseline-v2"
    )

    assert len(vector) == 1024
    assert client.call == {
        "url": "https://workspace.example.test/compatible-mode/v1/embeddings",
        "headers": {"Authorization": "Bearer local-test-key", "Content-Type": "application/json"},
        "json": {
            "model": DASHSCOPE_TEXT_EMBEDDING_V4,
            "input": "synthetic evaluation input",
            "encoding_format": "float",
            "dimensions": 1024,
        },
        "timeout": 3.5,
    }


def test_environment_must_match_the_fixed_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DASHSCOPE_API_KEY", "local-test-key")
    monkeypatch.setenv("DASHSCOPE_BASE_URL", "https://workspace.example.test/compatible-mode/v1")
    monkeypatch.setenv("DASHSCOPE_EMBEDDING_MODEL", DASHSCOPE_TEXT_EMBEDDING_V4)
    monkeypatch.setenv("DASHSCOPE_EMBEDDING_DIMENSION", "1024")

    provider = DashScopeEmbeddingProvider.from_environment(
        configuration_version="dashscope-baseline-v2",
        expected_dimension=1024,
        request_timeout_seconds=3.5,
    )

    assert isinstance(provider, DashScopeEmbeddingProvider)

    monkeypatch.setenv("DASHSCOPE_EMBEDDING_MODEL", "different-model")
    with pytest.raises(EmbeddingProviderUnavailable, match="dashscope_embedding_model_not_baseline"):
        DashScopeEmbeddingProvider.from_environment(
            configuration_version="dashscope-baseline-v2",
            expected_dimension=1024,
            request_timeout_seconds=3.5,
        )

    monkeypatch.setenv("DASHSCOPE_EMBEDDING_MODEL", DASHSCOPE_TEXT_EMBEDDING_V4)
    monkeypatch.setenv("DASHSCOPE_EMBEDDING_DIMENSION", "1536")
    with pytest.raises(EmbeddingProviderUnavailable, match="dashscope_embedding_dimension_not_baseline"):
        DashScopeEmbeddingProvider.from_environment(
            configuration_version="dashscope-baseline-v2",
            expected_dimension=1024,
            request_timeout_seconds=3.5,
        )


@pytest.mark.asyncio
async def test_rejects_wrong_dimension_and_unsafe_response() -> None:
    with pytest.raises(EmbeddingProviderUnavailable, match="candidate_configuration_invalid"):
        DashScopeEmbeddingProvider(
            api_key="local-test-key",
            configuration_version="dashscope-baseline-v2",
            expected_dimension=1536,
            request_timeout_seconds=3.5,
            client=_Client(_Response(status_code=200, payload={})),
            base_url="https://workspace.example.test/compatible-mode/v1",
        )

    with pytest.raises(EmbeddingProviderUnavailable, match="embedding_provider_response_invalid"):
        await _provider(_Client(_Response(status_code=200, payload={"data": [{"embedding": [0.1] * 1023}]}))).embed(
            text="synthetic evaluation input", config_version="dashscope-baseline-v2"
        )
