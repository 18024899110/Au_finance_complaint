"""Hand-verifiable retrieval metrics with explicit hard-security conjunction."""

from __future__ import annotations

import math
from collections.abc import Hashable, Iterable, Mapping, Sequence


# 1. 输入：调用方传入的 expected、actual、k。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def recall_at_k[Identifier: Hashable](
    expected: Iterable[Identifier], actual: Sequence[Identifier], k: int
) -> float:
    expected_set = set(expected)
    return 1.0 if not expected_set else len(expected_set & set(actual[:k])) / len(expected_set)


# 1. 输入：调用方传入的 expected、actual、k。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def precision_at_k[Identifier: Hashable](
    expected: Iterable[Identifier], actual: Sequence[Identifier], k: int
) -> float:
    if k < 1:
        raise ValueError("k must be at least one")
    return len(set(expected) & set(actual[:k])) / k


# 1. 输入：调用方传入的 expected、actual、k。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def average_precision_at_k[Identifier: Hashable](
    expected: Iterable[Identifier], actual: Sequence[Identifier], k: int
) -> float:
    expected_set = set(expected)
    if not expected_set:
        return 1.0 if not actual[:k] else 0.0
    hits = 0
    score = 0.0
    for rank, identifier in enumerate(actual[:k], start=1):
        if identifier in expected_set:
            hits += 1
            score += hits / rank
    return score / min(len(expected_set), k)


# 1. 输入：调用方传入的 expected_sets、actual_rankings。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def mean_reciprocal_rank[Identifier: Hashable](
    expected_sets: Iterable[Iterable[Identifier]], actual_rankings: Iterable[Sequence[Identifier]]
) -> float:
    values: list[float] = []
    for expected, actual in zip(expected_sets, actual_rankings, strict=True):
        expected_set = set(expected)
        first = next((rank for rank, item in enumerate(actual, start=1) if item in expected_set), None)
        values.append(0.0 if first is None else 1 / first)
    return 0.0 if not values else sum(values) / len(values)


# 1. 输入：调用方传入的 expected、actual、k。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def normalized_discounted_cumulative_gain[Identifier: Hashable](
    expected: Iterable[Identifier], actual: Sequence[Identifier], k: int
) -> float:
    expected_set = set(expected)
    if not expected_set:
        return 1.0 if not actual[:k] else 0.0
    observed = sum(
        1 / math.log2(rank + 1)
        for rank, identifier in enumerate(actual[:k], start=1)
        if identifier in expected_set
    )
    ideal = sum(1 / math.log2(rank + 1) for rank in range(1, min(len(expected_set), k) + 1))
    return observed / ideal


# 1. 输入：调用方传入的 expected、actual。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def source_version_accuracy(expected: Iterable[str], actual: Iterable[str]) -> float:
    return float(set(expected) == set(actual))


# 1. 输入：调用方传入的 expected、actual。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def no_answer_accuracy(expected: Iterable[bool], actual: Iterable[bool]) -> float:
    expected_values = tuple(expected)
    actual_values = tuple(actual)
    if len(expected_values) != len(actual_values):
        raise ValueError("expected and actual values must have the same length")
    return 1.0 if not expected_values else sum(
        wanted == observed for wanted, observed in zip(expected_values, actual_values, strict=True)
    ) / len(expected_values)


# 1. 输入：调用方传入的 values、quantile。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def latency_percentile(values: Iterable[float], quantile: float) -> float:
    observations = sorted(values)
    if not observations:
        raise ValueError("at least one latency observation is required")
    if not 0 <= quantile <= 1:
        raise ValueError("quantile must be between zero and one")
    position = (len(observations) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return observations[lower]
    return observations[lower] + (observations[upper] - observations[lower]) * (position - lower)


# 1. 输入：调用方传入的 observations。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def total_token_use(observations: Iterable[Mapping[str, int | float]]) -> int:
    return int(
        sum(value for observation in observations for key, value in observation.items() if key.endswith("_tokens"))
    )


# 1. 输入：调用方传入的 observations。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def total_provider_cost(observations: Iterable[Mapping[str, int | float]]) -> float:
    return sum(float(observation.get("cost", 0.0)) for observation in observations)


# 1. 输入：调用方传入的 outcomes。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def hard_security_passed(outcomes: Mapping[str, bool]) -> bool:
    if not outcomes:
        raise ValueError("at least one hard security outcome is required")
    return all(outcomes.values())
