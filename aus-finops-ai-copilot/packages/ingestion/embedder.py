"""
OpenAI embedding client — batch embedding generation for document chunks.

Model: text-embedding-3-small (1536 dimensions)
  - Cost: ~$0.02 / 1M tokens — suitable for a knowledge base of thousands of docs
  - Context window: 8192 tokens per input
  - Normalized output: L2 normalized for cosine similarity

Batching strategy:
  - Max 100 texts per API call (OpenAI recommended)
  - Max 300k tokens per batch (safety margin below 600k limit)
  - Exponential backoff on rate limit errors (429)

Usage:
    embedder = EmbeddingClient()
    chunks = chunk_document(parsed_doc, ...)
    vectors = embedder.embed_chunks([c.content for c in chunks])
    for chunk, vector in zip(chunks, vectors):
        chunk.embedding = vector
"""
from __future__ import annotations

import time
from typing import Callable

import structlog

logger = structlog.get_logger(__name__)

# OpenAI batch limits
_MAX_TEXTS_PER_BATCH = 100
_MAX_TOKENS_PER_BATCH = 300_000
_APPROX_TOKENS_PER_CHAR = 0.25   # rough estimate before tiktoken


class EmbeddingClient:
    """
    Synchronous OpenAI embedding client for use in Celery workers.

    For async usage from FastAPI, wrap calls with asyncio.run_in_executor.
    用法
    loop = asyncio.get_event_loop() 叫调度员
    vectors = await loop.run_in_executor(None, embedder.embed_texts, texts) 把任务交给调度员 放到某一个线程里执行 这样就不会阻碍主进程了
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "text-embedding-3-small",
        dimensions: int = 1536,
    ) -> None:
        try:
            from openai import OpenAI
        except ImportError:
            raise ImportError("openai is required: pip install openai")

        import os
        key = api_key or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise ValueError(
                "OPENAI_API_KEY must be set in environment or passed to EmbeddingClient"
            )

        self.client = OpenAI(api_key=key)
        self.model = model
        self.dimensions = dimensions

    def embed_texts(
        self,
        texts: list[str],
        on_progress: Callable[[int, int], None] | None = None,
    ) -> list[list[float]]:
        """
        Embed a list of text strings. Returns a list of float vectors in the same order.

        Batches automatically. Rate limit errors are retried with exponential backoff.

        Args:
            texts:       List of strings to embed (each must be ≤ 8192 tokens)
            on_progress: Optional callback(processed, total) for progress reporting
        """
        if not texts:
            return []

        results: list[list[float] | None] = [None] * len(texts)
        #这是一个占位列表 每批返回后通过 current_indices 把向量写回对应的下标位置，而不是按顺序追加。占位列表保证最终结果的顺序和原始 texts 完全一致
        batches = self._make_batches(texts)
        processed = 0

        for batch_texts, batch_indices in batches:
            batch_vectors = self._embed_batch_with_retry(batch_texts)
            for local_idx, global_idx in enumerate(batch_indices):
                results[global_idx] = batch_vectors[local_idx]
            processed += len(batch_texts)
            if on_progress:
                on_progress(processed, len(texts))

        # Verify no None results slipped through
        missing = [i for i, v in enumerate(results) if v is None]
        if missing:
            raise RuntimeError(f"Failed to embed {len(missing)} texts at indices: {missing[:5]}")

        return results  # type: ignore[return-value]

    def embed_query(self, query: str) -> list[float]:
        """Embed a single query string for retrieval time search."""
        vectors = self.embed_texts([query])
        return vectors[0]

    # ── Private ───────────────────────────────────────────────────────────────

    def _make_batches(
        self,
        texts: list[str],
    ) -> list[tuple[list[str], list[int]]]:
        """Split texts into batches respecting count and token limits."""
        batches: list[tuple[list[str], list[int]]] = []
        current_texts: list[str] = []
        current_indices: list[int] = []
        current_token_estimate = 0

        for i, text in enumerate(texts):
            token_estimate = int(len(text) * _APPROX_TOKENS_PER_CHAR) + 1
            #考虑开销 只是粗略估算

            if current_texts and (
                len(current_texts) >= _MAX_TEXTS_PER_BATCH
                or current_token_estimate + token_estimate > _MAX_TOKENS_PER_BATCH
            ):
                batches.append((current_texts, current_indices))
                current_texts = []
                current_indices = []
                current_token_estimate = 0

            current_texts.append(text)
            current_indices.append(i)
            current_token_estimate += token_estimate

        if current_texts:
            batches.append((current_texts, current_indices))

        return batches

    def _embed_batch_with_retry(
        self,
        texts: list[str],
        max_retries: int = 4,
    ) -> list[list[float]]:
        """Call OpenAI embeddings API with exponential backoff on rate limits."""
        from openai import RateLimitError, APIError

        delay = 1.0
        for attempt in range(max_retries):
            try:
                response = self.client.embeddings.create(
                    model=self.model,
                    input=texts,
                    encoding_format="float",
                )
                #终究还是调用了openai的东西咧
                # Sort by index to ensure order matches input
                sorted_data = sorted(response.data, key=lambda d: d.index)
                return [d.embedding for d in sorted_data]

            except RateLimitError:
                if attempt == max_retries - 1:
                    raise
                logger.warning(
                    "openai_rate_limit",
                    attempt=attempt + 1,
                    retry_in_seconds=delay,
                    batch_size=len(texts),
                )
                time.sleep(delay)
                delay = min(delay * 2, 60)

            except APIError as e:
                if attempt == max_retries - 1:
                    raise
                logger.warning(
                    "openai_api_error",
                    error=str(e),
                    attempt=attempt + 1,
                )
                time.sleep(delay)
                delay *= 2

        raise RuntimeError("All embedding retry attempts exhausted")
