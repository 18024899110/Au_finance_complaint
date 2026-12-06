"""Evaluation-only adapter for the fixed self-hosted cross-encoder baseline."""

from __future__ import annotations

import asyncio
import hashlib
import math
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

BGE_RERANKER_V2_M3 = "BAAI/bge-reranker-v2-m3"


class RerankerProviderUnavailable(RuntimeError):
    """The local reranker cannot safely score the bounded candidate set."""


@dataclass(frozen=True, slots=True)
class RerankCandidate:
    """One PostgreSQL-authoritative candidate prepared for second-stage scoring."""

    candidate_id: str
    text: str


@dataclass(frozen=True, slots=True)
class RerankScore:
    """A model relevance score; it is not an authorization or fact-confidence score."""

    candidate_id: str
    score: float
    rank: int


class LocalRerankerRuntime(Protocol):
    """Minimal synchronous inference surface, isolated behind the async provider."""

    def score_pairs(
        self,
        pairs: Sequence[tuple[str, str]],
        *,
        batch_size: int,
    ) -> Sequence[float]: ...


class LocalRerankerLoader(Protocol):
    """Loads an already-provisioned local model without downloading artifacts."""

    def __call__(self, *, model_path: Path, device: str) -> LocalRerankerRuntime: ...


class SelfHostedBgeReranker:
    """Scores a bounded candidate set with the approved local BGE model only."""

    def __init__(
        self,
        *,
        model_id: str,
        configuration_version: str,
        runtime: LocalRerankerRuntime,
    ) -> None:
        if model_id != BGE_RERANKER_V2_M3:
            raise RerankerProviderUnavailable("self_hosted_reranker_model_not_baseline")
        if not configuration_version.strip():
            raise RerankerProviderUnavailable("self_hosted_reranker_configuration_missing")
        self._configuration_version = configuration_version
        self._runtime = runtime
        # Evaluation sweeps repeat identical pairs across cutoff candidates.
        # Keep only fingerprints and scores in memory; never persist the text.
        self._score_cache: dict[tuple[str, str], float] = {}

    @classmethod
    def from_environment(
        cls,
        *,
        configuration_version: str,
        loader: LocalRerankerLoader | None = None,
    ) -> SelfHostedBgeReranker:
        """Build from an explicit local model directory; network model downloads are forbidden."""
        model_id = os.environ.get("RERANKER_MODEL_ID", "")
        if not model_id:
            raise RerankerProviderUnavailable("self_hosted_reranker_model_not_configured")
        if model_id != BGE_RERANKER_V2_M3:
            raise RerankerProviderUnavailable("self_hosted_reranker_model_not_baseline")
        model_path_text = os.environ.get("RERANKER_MODEL_PATH", "")
        if not model_path_text:
            raise RerankerProviderUnavailable("self_hosted_reranker_model_path_not_configured")
        model_path = Path(model_path_text)
        if not model_path.is_absolute() or not model_path.is_dir():
            raise RerankerProviderUnavailable("self_hosted_reranker_model_path_invalid")
        device = os.environ.get("RERANKER_DEVICE", "")
        if not _is_cuda_device(device):
            raise RerankerProviderUnavailable("self_hosted_reranker_device_not_cuda")
        runtime_loader = loader or load_local_cross_encoder
        return cls(
            model_id=model_id,
            configuration_version=configuration_version,
            runtime=runtime_loader(model_path=model_path, device=device),
        )

    async def rerank(
        self,
        *,
        query_text: str,
        candidates: Sequence[RerankCandidate],
        config_version: str,
        max_candidates: int,
        batch_size: int,
        timeout_seconds: float,
    ) -> tuple[RerankScore, ...]:
        """Score only the already-authorized bounded candidate set.

        Cutoff selection belongs to the evaluated retrieval configuration, not this provider.
        """
        if config_version != self._configuration_version:
            raise RerankerProviderUnavailable("self_hosted_reranker_configuration_version_mismatch")
        if not query_text:
            raise RerankerProviderUnavailable("self_hosted_reranker_query_empty")
        if max_candidates < 1 or batch_size < 1 or timeout_seconds <= 0:
            raise RerankerProviderUnavailable("self_hosted_reranker_request_invalid")
        if len(candidates) > max_candidates:
            raise RerankerProviderUnavailable("self_hosted_reranker_candidate_limit_exceeded")
        if not candidates:
            return ()
        _validate_candidates(candidates)
        query_fingerprint = _fingerprint(query_text)
        candidate_keys = tuple(
            (query_fingerprint, _fingerprint(candidate.text))
            for candidate in candidates
        )
        cached_scores = tuple(self._score_cache.get(key) for key in candidate_keys)
        missing = tuple(
            (index, candidate)
            for index, (candidate, score) in enumerate(zip(candidates, cached_scores, strict=True))
            if score is None
        )
        if missing:
            pairs = tuple((query_text, candidate.text) for _, candidate in missing)
        else:
            return _rank_scores(candidates, tuple(score for score in cached_scores if score is not None))
        try:
            scores = await asyncio.wait_for(
                asyncio.to_thread(self._runtime.score_pairs, pairs, batch_size=batch_size),
                timeout=timeout_seconds,
            )
        except TimeoutError as error:
            raise RerankerProviderUnavailable("self_hosted_reranker_timeout") from error
        except Exception as error:
            raise RerankerProviderUnavailable("self_hosted_reranker_inference_failed") from error
        if len(scores) != len(missing) or any(not _is_finite_score(score) for score in scores):
            raise RerankerProviderUnavailable("self_hosted_reranker_response_invalid")
        for (index, _), score in zip(missing, scores, strict=True):
            self._score_cache[candidate_keys[index]] = float(score)
            cached_scores = cached_scores[:index] + (float(score),) + cached_scores[index + 1 :]
        return _rank_scores(candidates, tuple(score for score in cached_scores if score is not None))


class SentenceTransformersCrossEncoderRuntime:
    """The optional local sentence-transformers binding used after controlled provisioning."""

    def __init__(self, cross_encoder: object) -> None:
        self._cross_encoder = cross_encoder

    def score_pairs(
        self,
        pairs: Sequence[tuple[str, str]],
        *,
        batch_size: int,
    ) -> Sequence[float]:
        predict = getattr(self._cross_encoder, "predict", None)
        if not callable(predict):
            raise RuntimeError("cross_encoder_predict_missing")
        values = predict(list(pairs), batch_size=batch_size, show_progress_bar=False)
        return tuple(float(value) for value in values)


def load_local_cross_encoder(*, model_path: Path, device: str) -> LocalRerankerRuntime:
    """Load only an existing CUDA model directory and never contact a model registry."""
    try:
        import torch  # type: ignore[import-not-found]
    except ImportError as error:
        raise RerankerProviderUnavailable("self_hosted_reranker_runtime_missing") from error
    if not torch.cuda.is_available():
        raise RerankerProviderUnavailable("self_hosted_reranker_cuda_unavailable")
    try:
        from sentence_transformers import CrossEncoder  # type: ignore[import-not-found]
    except ImportError as error:
        raise RerankerProviderUnavailable("self_hosted_reranker_runtime_missing") from error
    try:
        cross_encoder = CrossEncoder(
            str(model_path),
            device=device,
            local_files_only=True,
            trust_remote_code=False,
        )
    except Exception as error:
        raise RerankerProviderUnavailable("self_hosted_reranker_model_load_failed") from error
    return SentenceTransformersCrossEncoderRuntime(cross_encoder)


def _validate_candidates(candidates: Sequence[RerankCandidate]) -> None:
    candidate_ids = {candidate.candidate_id for candidate in candidates}
    if len(candidate_ids) != len(candidates):
        raise RerankerProviderUnavailable("self_hosted_reranker_candidate_ids_not_unique")
    if any(not candidate.candidate_id or not candidate.text for candidate in candidates):
        raise RerankerProviderUnavailable("self_hosted_reranker_candidate_invalid")


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _rank_scores(
    candidates: Sequence[RerankCandidate], scores: Sequence[float]
) -> tuple[RerankScore, ...]:
    ranked = sorted(
        enumerate(zip(candidates, scores, strict=True)),
        key=lambda item: (-float(item[1][1]), item[0]),
    )
    return tuple(
        RerankScore(candidate_id=candidate.candidate_id, score=float(score), rank=rank)
        for rank, (_, (candidate, score)) in enumerate(ranked, start=1)
    )


def _is_cuda_device(device: str) -> bool:
    return bool(re.fullmatch(r"cuda(?::[0-9]+)?", device))


def _is_finite_score(score: object) -> bool:
    return isinstance(score, int | float) and not isinstance(score, bool) and math.isfinite(float(score))
