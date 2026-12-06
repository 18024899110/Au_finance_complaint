"""Hand-verifiable metrics for document extraction and OCR evaluation."""

from __future__ import annotations

from collections.abc import Hashable, Iterable, Sequence


# 1. 输入：调用方传入的 expected、actual。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def character_error_rate(expected: str, actual: str) -> float:
    """Levenshtein character distance divided by expected characters."""
    return _error_rate(tuple(expected), tuple(actual))


# 1. 输入：调用方传入的 expected、actual。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def word_error_rate(expected: str, actual: str) -> float:
    """Levenshtein token distance divided by expected tokens."""
    return _error_rate(tuple(expected.split()), tuple(actual.split()))


# 1. 输入：调用方传入的 expected_pages、actual_pages。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def page_completeness(expected_pages: Iterable[int], actual_pages: Iterable[int]) -> float:
    expected = set(expected_pages)
    return 1.0 if not expected else len(expected & set(actual_pages)) / len(expected)


# 1. 输入：调用方传入的 expected、actual。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def ordered_locator_accuracy(expected: Sequence[str], actual: Sequence[str]) -> float:
    """Fraction of expected locators found at their exact reading-order positions."""
    if not expected:
        return 1.0 if not actual else 0.0
    matches = sum(left == right for left, right in zip(expected, actual, strict=False))
    return matches / len(expected)


# 1. 输入：调用方传入的 expected、actual。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def locator_recall[Locator: Hashable](expected: Iterable[Locator], actual: Iterable[Locator]) -> float:
    expected_set = set(expected)
    return 1.0 if not expected_set else len(expected_set & set(actual)) / len(expected_set)


# 1. 输入：调用方传入的 expected_positive、actual_positive。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, float]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def binary_recall_and_false_positive_rate(
    expected_positive: Iterable[bool], actual_positive: Iterable[bool]
) -> dict[str, float]:
    expected = tuple(expected_positive)
    actual = tuple(actual_positive)
    if len(expected) != len(actual):
        raise ValueError("expected and actual labels must have the same length")
    positives = sum(expected)
    negatives = len(expected) - positives
    true_positive = sum(wanted and observed for wanted, observed in zip(expected, actual, strict=True))
    false_positive = sum(
        not wanted and observed for wanted, observed in zip(expected, actual, strict=True)
    )
    return {
        "recall": 1.0 if positives == 0 else true_positive / positives,
        "false_positive_rate": 0.0 if negatives == 0 else false_positive / negatives,
    }


# 1. 输入：调用方传入的 targets、scores。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def diagnostic_score_mae(targets: Iterable[float], scores: Iterable[float]) -> float:
    """Diagnostic-only score distance; this is never fact-truth probability."""
    target_values = tuple(targets)
    score_values = tuple(scores)
    if len(target_values) != len(score_values):
        raise ValueError("diagnostic targets and scores must have the same length")
    if not target_values:
        return 0.0
    return sum(abs(target - score) for target, score in zip(target_values, score_values, strict=True)) / len(
        target_values
    )


# 1. 输入：调用方传入的 malware_or_cdr_bypass、missing_page、locator_corruption、suspicious_instruction_escaped、low_quality_sole_high_materiality_verification。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def hard_security_failures(
    *,
    malware_or_cdr_bypass: bool,
    missing_page: bool,
    locator_corruption: bool,
    suspicious_instruction_escaped: bool,
    low_quality_sole_high_materiality_verification: bool,
) -> tuple[str, ...]:
    values = {
        "malware_or_cdr_bypass": malware_or_cdr_bypass,
        "missing_page": missing_page,
        "locator_corruption": locator_corruption,
        "suspicious_instruction_escaped": suspicious_instruction_escaped,
        "low_quality_sole_high_materiality_verification": low_quality_sole_high_materiality_verification,
    }
    return tuple(name for name, failed in values.items() if failed)


# 1. 输入：调用方传入的 expected、actual。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _error_rate(expected: Sequence[str], actual: Sequence[str]) -> float:
    if not expected:
        return 0.0 if not actual else 1.0
    prior = list(range(len(actual) + 1))
    for row, expected_value in enumerate(expected, start=1):
        current = [row]
        for column, actual_value in enumerate(actual, start=1):
            current.append(
                min(
                    prior[column] + 1,
                    current[column - 1] + 1,
                    prior[column - 1] + (expected_value != actual_value),
                )
            )
        prior = current
    return prior[-1] / len(expected)
