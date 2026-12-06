"""Fail-closed DashScope OpenAI-compatible embedding baseline adapter."""

from __future__ import annotations

import os

import httpx

from packages.retrieval.openai_compatible_embedding import (
    EmbeddingProviderUnavailable,
    EmbeddingsHttpClient,
    OpenAICompatibleEmbeddingProvider,
)

DASHSCOPE_TEXT_EMBEDDING_V4 = "text-embedding-v4"


class DashScopeEmbeddingProvider(OpenAICompatibleEmbeddingProvider):
    """DashScope baseline adapter; it is evaluation-only until all activation gates pass."""

    # 1. 输入：调用方传入的 self、api_key、configuration_version、expected_dimension、request_timeout_seconds、client、base_url。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 DashScopeEmbeddingProvider 所属的业务约束。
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
        base_url: str,
    ) -> None:
        super().__init__(
            api_key=api_key,
            model=DASHSCOPE_TEXT_EMBEDDING_V4,
            configuration_version=configuration_version,
            expected_dimension=expected_dimension,
            allowed_dimensions={1024},
            request_timeout_seconds=request_timeout_seconds,
            client=client,
            base_url=base_url,
        )

    # 1. 输入：调用方传入的 cls、configuration_version、expected_dimension、request_timeout_seconds。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 DashScopeEmbeddingProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 DashScopeEmbeddingProvider；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @classmethod
    def from_environment(
        cls,
        *,
        configuration_version: str,
        expected_dimension: int,
        request_timeout_seconds: float,
    ) -> DashScopeEmbeddingProvider:
        """Load only the fixed DashScope baseline settings from the local process environment."""
        api_key = os.environ.get("DASHSCOPE_API_KEY", "")
        base_url = os.environ.get("DASHSCOPE_BASE_URL", "")
        model = os.environ.get("DASHSCOPE_EMBEDDING_MODEL", "")
        configured_dimension = os.environ.get("DASHSCOPE_EMBEDDING_DIMENSION", "")
        if not api_key:
            raise EmbeddingProviderUnavailable("dashscope_api_key_not_configured")
        if not base_url:
            raise EmbeddingProviderUnavailable("dashscope_base_url_not_configured")
        if model != DASHSCOPE_TEXT_EMBEDDING_V4:
            raise EmbeddingProviderUnavailable("dashscope_embedding_model_not_baseline")
        if configured_dimension != str(expected_dimension):
            raise EmbeddingProviderUnavailable("dashscope_embedding_dimension_not_baseline")
        return cls(
            api_key=api_key,
            configuration_version=configuration_version,
            expected_dimension=expected_dimension,
            request_timeout_seconds=request_timeout_seconds,
            client=httpx.AsyncClient(),
            base_url=base_url,
        )
