"""Fail-closed OpenAI embedding candidate adapter."""

from __future__ import annotations

import os

import httpx

from packages.retrieval.openai_compatible_embedding import (
    EmbeddingProviderUnavailable,
    EmbeddingsHttpClient,
    OpenAICompatibleEmbeddingProvider,
)

TEXT_EMBEDDING_3_LARGE = "text-embedding-3-large"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
OPENAI_EMBEDDINGS_URL = f"{DEFAULT_OPENAI_BASE_URL}/embeddings"


class OpenAIEmbeddingProvider(OpenAICompatibleEmbeddingProvider):
    """OpenAI candidate adapter; it remains unconnected to the runtime composition root."""

    # 1. 输入：调用方传入的 self、api_key、configuration_version、expected_dimension、request_timeout_seconds、client、base_url。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 OpenAIEmbeddingProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(
        self,
        *,
        api_key: str,
        configuration_version: str,
        expected_dimension: int,
        request_timeout_seconds: float,
        client: EmbeddingsHttpClient,
        base_url: str = DEFAULT_OPENAI_BASE_URL,
    ) -> None:
        super().__init__(
            api_key=api_key,
            model=TEXT_EMBEDDING_3_LARGE,
            configuration_version=configuration_version,
            expected_dimension=expected_dimension,
            allowed_dimensions={1024, 3072},
            request_timeout_seconds=request_timeout_seconds,
            client=client,
            base_url=base_url,
        )

    # 1. 输入：调用方传入的 cls、configuration_version、expected_dimension、request_timeout_seconds。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 OpenAIEmbeddingProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 OpenAIEmbeddingProvider；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @classmethod
    def from_environment(
        cls,
        *,
        configuration_version: str,
        expected_dimension: int,
        request_timeout_seconds: float,
    ) -> OpenAIEmbeddingProvider:
        """Build an unactivated candidate adapter from the local process environment only."""
        api_key = os.environ.get("OPENAI_API_KEY", "")
        if not api_key:
            raise EmbeddingProviderUnavailable("openai_api_key_not_configured")
        return cls(
            api_key=api_key,
            configuration_version=configuration_version,
            expected_dimension=expected_dimension,
            request_timeout_seconds=request_timeout_seconds,
            client=httpx.AsyncClient(),
            base_url=os.environ.get("OPENAI_BASE_URL", DEFAULT_OPENAI_BASE_URL),
        )
