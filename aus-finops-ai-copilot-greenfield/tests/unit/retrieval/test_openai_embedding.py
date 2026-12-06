from typing import Any

import pytest

from packages.retrieval.openai_embedding import (
    OPENAI_EMBEDDINGS_URL,
    TEXT_EMBEDDING_3_LARGE,
    EmbeddingProviderUnavailable,
    OpenAIEmbeddingProvider,
)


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


def _provider(client: _Client, *, dimension: int = 1024) -> OpenAIEmbeddingProvider:
    return OpenAIEmbeddingProvider(
        api_key="local-test-key",
        configuration_version="embedding-evaluation-v1",
        expected_dimension=dimension,
        request_timeout_seconds=3.5,
        client=client,
    )


@pytest.mark.asyncio
async def test_requests_only_the_confirmed_candidate_model_and_selected_dimension() -> None:
    client = _Client(_Response(status_code=200, payload={"data": [{"embedding": [0.1] * 1024}]}))

    vector = await _provider(client).embed(text="synthetic evaluation input", config_version="embedding-evaluation-v1")

    assert len(vector) == 1024
    assert client.call == {
        "url": OPENAI_EMBEDDINGS_URL,
        "headers": {"Authorization": "Bearer local-test-key", "Content-Type": "application/json"},
        "json": {
            "model": TEXT_EMBEDDING_3_LARGE,
            "input": "synthetic evaluation input",
            "encoding_format": "float",
            "dimensions": 1024,
        },
        "timeout": 3.5,
    }


@pytest.mark.asyncio
async def test_uses_a_configured_openai_compatible_base_url() -> None:
    client = _Client(_Response(status_code=200, payload={"data": [{"embedding": [0.1] * 1024}]}))
    provider = OpenAIEmbeddingProvider(
        api_key="local-test-key",
        configuration_version="embedding-evaluation-v1",
        expected_dimension=1024,
        request_timeout_seconds=3.5,
        client=client,
        base_url="https://relay.example.test/v1/",
    )

    await provider.embed(text="synthetic evaluation input", config_version="embedding-evaluation-v1")

    assert client.call is not None
    assert client.call["url"] == "https://relay.example.test/v1/embeddings"


@pytest.mark.asyncio
async def test_adds_v1_to_an_openai_compatible_relay_root_url() -> None:
    client = _Client(_Response(status_code=200, payload={"data": [{"embedding": [0.1] * 1024}]}))
    provider = OpenAIEmbeddingProvider(
        api_key="local-test-key",
        configuration_version="embedding-evaluation-v1",
        expected_dimension=1024,
        request_timeout_seconds=3.5,
        client=client,
        base_url="https://relay.example.test",
    )

    await provider.embed(text="synthetic evaluation input", config_version="embedding-evaluation-v1")

    assert client.call is not None
    assert client.call["url"] == "https://relay.example.test/v1/embeddings"


@pytest.mark.asyncio
async def test_rejects_configuration_drift_before_sending_input() -> None:
    client = _Client(_Response(status_code=200, payload={"data": [{"embedding": [0.1] * 1024}]}))

    with pytest.raises(EmbeddingProviderUnavailable, match="configuration_version_mismatch"):
        await _provider(client).embed(text="must not leave process", config_version="different-version")

    assert client.call is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("response", "reason_code"),
    [
        (_Response(status_code=401, payload={}), "embedding_provider_authentication_failed"),
        (_Response(status_code=404, payload={}), "embedding_provider_endpoint_or_model_not_found"),
        (_Response(status_code=429, payload={}), "embedding_provider_rate_limited"),
        (_Response(status_code=503, payload={}), "embedding_provider_server_error"),
        (_Response(status_code=200, payload={"data": [{"embedding": [0.1] * 1023}]}), "embedding_provider_response_invalid"),
        (_Response(status_code=200, payload={"data": [{"embedding": [float("nan")] * 1024}]}), "embedding_provider_response_invalid"),
        (RuntimeError("transport unavailable"), "embedding_provider_request_failed"),
    ],
)
async def test_fails_closed_for_provider_or_response_errors(
    response: _Response | Exception, reason_code: str
) -> None:
    with pytest.raises(EmbeddingProviderUnavailable, match=reason_code) as error:
        await _provider(_Client(response)).embed(
            text="synthetic evaluation input", config_version="embedding-evaluation-v1"
        )

    assert "synthetic evaluation input" not in str(error.value)


def test_rejects_unregistered_dimension_and_missing_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(EmbeddingProviderUnavailable, match="candidate_configuration_invalid"):
        _provider(_Client(_Response(status_code=200, payload={})), dimension=1536)

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(EmbeddingProviderUnavailable, match="openai_api_key_not_configured"):
        OpenAIEmbeddingProvider.from_environment(
            configuration_version="embedding-evaluation-v1",
            expected_dimension=1024,
            request_timeout_seconds=3.5,
        )

    with pytest.raises(EmbeddingProviderUnavailable, match="embedding_base_url_invalid"):
        OpenAIEmbeddingProvider(
            api_key="local-test-key",
            configuration_version="embedding-evaluation-v1",
            expected_dimension=1024,
            request_timeout_seconds=3.5,
            client=_Client(_Response(status_code=200, payload={})),
            base_url="http://relay.example.test/v1",
        )
