"""Shared fail-closed transport for OpenAI-compatible embedding providers."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence, Set
from typing import Protocol, cast
from urllib.parse import urlsplit, urlunsplit


class EmbeddingProviderUnavailable(RuntimeError):
    """The candidate provider is missing configuration or returned an unsafe response."""


class EmbeddingsHttpResponse(Protocol):
    status_code: int

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 EmbeddingsHttpResponse 所属的业务约束。
    # 3. 输出：返回签名约定的 object；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def json(self) -> object: ...


class EmbeddingsHttpClient(Protocol):
    # 1. 输入：调用方传入的 self、url、headers、json、timeout。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 EmbeddingsHttpClient 所属的业务约束。
    # 3. 输出：返回签名约定的 EmbeddingsHttpResponse；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def post(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        json: Mapping[str, object],
        timeout: float,
    ) -> EmbeddingsHttpResponse: ...


class OpenAICompatibleEmbeddingProvider:
    """Issue one embedding request without retaining input text, vectors, or credentials."""

    # 1. 输入：调用方传入的 self、api_key、model、configuration_version、expected_dimension、allowed_dimensions、request_timeout_seconds、client、base_url。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 OpenAICompatibleEmbeddingProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        configuration_version: str,
        expected_dimension: int,
        allowed_dimensions: Set[int],
        request_timeout_seconds: float,
        client: EmbeddingsHttpClient,
        base_url: str,
    ) -> None:
        if not api_key.strip() or not model.strip() or not configuration_version.strip():
            raise EmbeddingProviderUnavailable("embedding_provider_configuration_missing")
        if expected_dimension not in allowed_dimensions or request_timeout_seconds <= 0:
            raise EmbeddingProviderUnavailable("embedding_candidate_configuration_invalid")
        self._api_key = api_key
        self._model = model
        self._configuration_version = configuration_version
        self._expected_dimension = expected_dimension
        self._request_timeout_seconds = request_timeout_seconds
        self._client = client
        self._embeddings_url = embeddings_url(base_url)

    # 1. 输入：调用方传入的 self、text、config_version。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 OpenAICompatibleEmbeddingProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 Sequence[float]；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def embed(self, *, text: str, config_version: str) -> Sequence[float]:
        if config_version != self._configuration_version:
            raise EmbeddingProviderUnavailable("embedding_configuration_version_mismatch")
        if not text:
            raise EmbeddingProviderUnavailable("embedding_input_empty")
        try:
            response = await self._client.post(
                self._embeddings_url,
                headers={"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"},
                json={
                    "model": self._model,
                    "input": text,
                    "encoding_format": "float",
                    "dimensions": self._expected_dimension,
                },
                timeout=self._request_timeout_seconds,
            )
        except Exception as error:
            raise EmbeddingProviderUnavailable("embedding_provider_request_failed") from error
        if response.status_code != 200:
            raise EmbeddingProviderUnavailable(http_failure_code(response.status_code))
        return parse_embedding(response.json(), expected_dimension=self._expected_dimension)

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 OpenAICompatibleEmbeddingProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    async def aclose(self) -> None:
        """Release an environment-created HTTP client without exposing request state."""
        close = getattr(cast(object, self._client), "aclose", None)
        if close is not None:
            await close()


# 1. 输入：调用方传入的 base_url。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def embeddings_url(base_url: str) -> str:
    """Build a HTTPS OpenAI-compatible embeddings endpoint from a configured API base URL."""
    parsed = urlsplit(base_url.strip())
    if parsed.scheme != "https" or not parsed.netloc or parsed.query or parsed.fragment:
        raise EmbeddingProviderUnavailable("embedding_base_url_invalid")
    path = parsed.path.rstrip("/")
    if not path:
        path = "/v1"
    if not path.endswith("/v1"):
        raise EmbeddingProviderUnavailable("embedding_base_url_invalid")
    return urlunsplit((parsed.scheme, parsed.netloc, f"{path}/embeddings", "", ""))


# 1. 输入：调用方传入的 payload、expected_dimension。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[float, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def parse_embedding(payload: object, *, expected_dimension: int) -> tuple[float, ...]:
    """Validate exactly one finite dense vector from an OpenAI-compatible response."""
    if not isinstance(payload, Mapping):
        raise EmbeddingProviderUnavailable("embedding_provider_response_invalid")
    data = payload.get("data")
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], Mapping):
        raise EmbeddingProviderUnavailable("embedding_provider_response_invalid")
    embedding = data[0].get("embedding")
    if not isinstance(embedding, list) or len(embedding) != expected_dimension:
        raise EmbeddingProviderUnavailable("embedding_provider_response_invalid")
    if any(
        isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value)
        for value in embedding
    ):
        raise EmbeddingProviderUnavailable("embedding_provider_response_invalid")
    return tuple(float(value) for value in embedding)


# 1. 输入：调用方传入的 status_code。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def http_failure_code(status_code: int) -> str:
    """Classify safe HTTP failure categories without retaining provider response text."""
    if status_code in {401, 403}:
        return "embedding_provider_authentication_failed"
    if status_code == 404:
        return "embedding_provider_endpoint_or_model_not_found"
    if status_code == 429:
        return "embedding_provider_rate_limited"
    if 500 <= status_code <= 599:
        return "embedding_provider_server_error"
    return "embedding_provider_request_failed"
