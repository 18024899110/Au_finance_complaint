import time
from collections.abc import Sequence
from pathlib import Path

import pytest

from packages.retrieval.reranker import (
    BGE_RERANKER_V2_M3,
    RerankCandidate,
    RerankerProviderUnavailable,
    SelfHostedBgeReranker,
)


class _Runtime:
    def __init__(self, scores: Sequence[float] | Exception, *, wait: bool = False) -> None:
        self._scores = scores
        self._wait = wait
        self.pairs: Sequence[tuple[str, str]] | None = None
        self.batch_size: int | None = None
        self.calls = 0

    def score_pairs(
        self,
        pairs: Sequence[tuple[str, str]],
        *,
        batch_size: int,
    ) -> Sequence[float]:
        self.calls += 1
        self.pairs = pairs
        self.batch_size = batch_size
        if self._wait:
            time.sleep(0.05)
        if isinstance(self._scores, Exception):
            raise self._scores
        return self._scores


def _provider(runtime: _Runtime) -> SelfHostedBgeReranker:
    return SelfHostedBgeReranker(
        model_id=BGE_RERANKER_V2_M3,
        configuration_version="reranker-eval-v1",
        runtime=runtime,
    )


@pytest.mark.asyncio
async def test_reranks_authoritative_candidates_with_a_stable_tie_break() -> None:
    runtime = _Runtime((0.2, 0.8, 0.8))

    scores = await _provider(runtime).rerank(
        query_text="synthetic query",
        candidates=(
            RerankCandidate("first", "first text"),
            RerankCandidate("second", "second text"),
            RerankCandidate("third", "third text"),
        ),
        config_version="reranker-eval-v1",
        max_candidates=3,
        batch_size=2,
        timeout_seconds=1,
    )

    assert [(score.candidate_id, score.score, score.rank) for score in scores] == [
        ("second", 0.8, 1),
        ("third", 0.8, 2),
        ("first", 0.2, 3),
    ]
    assert runtime.pairs == (
        ("synthetic query", "first text"),
        ("synthetic query", "second text"),
        ("synthetic query", "third text"),
    )
    assert runtime.batch_size == 2


@pytest.mark.asyncio
async def test_reuses_in_memory_scores_for_identical_candidate_pairs() -> None:
    runtime = _Runtime((0.2, 0.9))
    provider = _provider(runtime)
    candidates = (RerankCandidate("one", "same"), RerankCandidate("two", "other"))
    first = await provider.rerank(
        query_text="query", candidates=candidates, config_version="reranker-eval-v1",
        max_candidates=2, batch_size=2, timeout_seconds=1.0,
    )
    second = await provider.rerank(
        query_text="query", candidates=candidates, config_version="reranker-eval-v1",
        max_candidates=2, batch_size=2, timeout_seconds=1.0,
    )
    assert first == second
    assert runtime.calls == 1


@pytest.mark.asyncio
async def test_reuses_pair_scores_when_candidate_batch_changes() -> None:
    runtime = _Runtime((0.2, 0.9))
    provider = _provider(runtime)
    await provider.rerank(
        query_text="query", candidates=(RerankCandidate("one", "same"), RerankCandidate("two", "other")),
        config_version="reranker-eval-v1", max_candidates=2, batch_size=2, timeout_seconds=1.0,
    )
    await provider.rerank(
        query_text="query", candidates=(RerankCandidate("two", "other"),),
        config_version="reranker-eval-v1", max_candidates=2, batch_size=2, timeout_seconds=1.0,
    )
    assert runtime.calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("candidates", "reason_code"),
    [
        (
            (RerankCandidate("same", "one"), RerankCandidate("same", "two")),
            "self_hosted_reranker_candidate_ids_not_unique",
        ),
        ((RerankCandidate("", "text"),), "self_hosted_reranker_candidate_invalid"),
        ((RerankCandidate("one", ""),), "self_hosted_reranker_candidate_invalid"),
    ],
)
async def test_rejects_invalid_candidates_before_inference(
    candidates: tuple[RerankCandidate, ...], reason_code: str
) -> None:
    with pytest.raises(RerankerProviderUnavailable, match=reason_code):
        await _provider(_Runtime((0.5,))).rerank(
            query_text="synthetic query",
            candidates=candidates,
            config_version="reranker-eval-v1",
            max_candidates=2,
            batch_size=1,
            timeout_seconds=1,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scores", "reason_code"),
    [
        ((0.2,), "self_hosted_reranker_response_invalid"),
        ((float("nan"), float("inf")), "self_hosted_reranker_response_invalid"),
        (RuntimeError("synthetic failure"), "self_hosted_reranker_inference_failed"),
    ],
)
async def test_fails_closed_for_invalid_or_failed_inference(
    scores: Sequence[float] | Exception, reason_code: str
) -> None:
    with pytest.raises(RerankerProviderUnavailable, match=reason_code):
        await _provider(_Runtime(scores)).rerank(
            query_text="synthetic query",
            candidates=(RerankCandidate("one", "one text"), RerankCandidate("two", "two text")),
            config_version="reranker-eval-v1",
            max_candidates=2,
            batch_size=1,
            timeout_seconds=1,
        )


@pytest.mark.asyncio
async def test_rejects_configuration_and_candidate_limit_mismatches() -> None:
    provider = _provider(_Runtime((0.5,)))
    candidate = RerankCandidate("one", "one text")

    with pytest.raises(RerankerProviderUnavailable, match="configuration_version_mismatch"):
        await provider.rerank(
            query_text="synthetic query",
            candidates=(candidate,),
            config_version="different",
            max_candidates=1,
            batch_size=1,
            timeout_seconds=1,
        )
    with pytest.raises(RerankerProviderUnavailable, match="candidate_limit_exceeded"):
        await provider.rerank(
            query_text="synthetic query",
            candidates=(candidate, RerankCandidate("two", "two text")),
            config_version="reranker-eval-v1",
            max_candidates=1,
            batch_size=1,
            timeout_seconds=1,
        )


@pytest.mark.asyncio
async def test_times_out_without_cpu_or_provider_fallback() -> None:
    with pytest.raises(RerankerProviderUnavailable, match="self_hosted_reranker_timeout"):
        await _provider(_Runtime((0.5,), wait=True)).rerank(
            query_text="synthetic query",
            candidates=(RerankCandidate("one", "one text"),),
            config_version="reranker-eval-v1",
            max_candidates=1,
            batch_size=1,
            timeout_seconds=0.001,
        )


def test_environment_requires_an_exact_local_cuda_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RERANKER_MODEL_ID", BGE_RERANKER_V2_M3)
    monkeypatch.setenv("RERANKER_MODEL_PATH", str(tmp_path))
    monkeypatch.setenv("RERANKER_DEVICE", "cuda:0")
    runtime = _Runtime((0.5,))

    provider = SelfHostedBgeReranker.from_environment(
        configuration_version="reranker-eval-v1",
        loader=lambda *, model_path, device: runtime,
    )

    assert isinstance(provider, SelfHostedBgeReranker)
    monkeypatch.setenv("RERANKER_DEVICE", "cpu")
    with pytest.raises(RerankerProviderUnavailable, match="device_not_cuda"):
        SelfHostedBgeReranker.from_environment(
            configuration_version="reranker-eval-v1",
            loader=lambda *, model_path, device: runtime,
        )
    monkeypatch.setenv("RERANKER_DEVICE", "cuda")
    monkeypatch.setenv("RERANKER_MODEL_ID", "different-model")
    with pytest.raises(RerankerProviderUnavailable, match="model_not_baseline"):
        SelfHostedBgeReranker.from_environment(
            configuration_version="reranker-eval-v1",
            loader=lambda *, model_path, device: pytest.fail("invalid model must not be loaded"),
        )


def test_requires_a_local_absolute_model_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RERANKER_MODEL_ID", BGE_RERANKER_V2_M3)
    monkeypatch.setenv("RERANKER_MODEL_PATH", "relative-model")
    monkeypatch.setenv("RERANKER_DEVICE", "cuda")

    with pytest.raises(RerankerProviderUnavailable, match="model_path_invalid"):
        SelfHostedBgeReranker.from_environment(
            configuration_version="reranker-eval-v1",
            loader=lambda *, model_path, device: _Runtime((0.5,)),
        )
