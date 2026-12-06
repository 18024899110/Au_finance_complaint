"""Deterministic Australian identifier recognizers.

The recognizer emits keyed fingerprints and locations only.  It never returns the detected value.
"""

import hashlib
import hmac
import re
from collections.abc import Iterable
from uuid import UUID

from packages.privacy.ocr_normalization import normalize_ocr_text
from packages.schemas.experience import PrivacyFinding, PrivacyRiskLevel

_PATTERNS: tuple[tuple[str, str, PrivacyRiskLevel], ...] = (
    ("email", r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", PrivacyRiskLevel.HIGH),
    ("phone", r"(?<!\d)(?:\+?61\s*4|04)(?:[\s-]?\d){8}(?!\d)", PrivacyRiskLevel.HIGH),
    ("tfn", r"(?<!\d)\d{3}[\s-]?\d{3}[\s-]?\d{3}(?!\d)", PrivacyRiskLevel.CRITICAL),
    ("bsb", r"(?<!\d)\d{3}[\s-]?\d{3}(?!\d)", PrivacyRiskLevel.HIGH),
    ("account_number", r"(?<!\d)\d{6,10}(?!\d)", PrivacyRiskLevel.CRITICAL),
    ("card_number", r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)", PrivacyRiskLevel.CRITICAL),
    ("medicare_number", r"(?<!\d)\d{4}[ -]?\d{5}[ -]?\d(?!\d)", PrivacyRiskLevel.CRITICAL),
    ("postcode", r"(?<!\d)(?:[2-9]\d{3})(?!\d)", PrivacyRiskLevel.MEDIUM),
)


class AustralianIdentifierRecognizer:
    # 1. 输入：调用方传入的 self、fingerprint_key。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 AustralianIdentifierRecognizer 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def __init__(self, *, fingerprint_key: bytes) -> None:
        if len(fingerprint_key) < 16:
            raise ValueError("fingerprint key must be at least 128 bits")
        self._key = fingerprint_key

    # 1. 输入：调用方传入的 self、text、location_prefix。
    # 2. 逻辑：检测输入中的风险、PII 或异常，并遵守 AustralianIdentifierRecognizer 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[PrivacyFinding, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def detect(self, *, text: str, location_prefix: str) -> tuple[PrivacyFinding, ...]:
        normalized = normalize_ocr_text(text)
        matches: list[PrivacyFinding] = []
        for category, pattern, severity in _PATTERNS:
            for match in re.finditer(pattern, normalized, flags=re.IGNORECASE):
                digest = hmac.new(self._key, match.group(0).encode(), hashlib.sha256).hexdigest()
                matches.append(
                    PrivacyFinding(
                        category=category,
                        location_code=f"{location_prefix}:{match.start()}",
                        severity=severity,
                        hard_block=severity is PrivacyRiskLevel.CRITICAL,
                        value_fingerprint=digest,
                        finding_id=_stable_id(digest, location_prefix, match.start()),
                    )
                )
        return tuple(_deduplicate(matches))


# 1. 输入：调用方传入的 value、location、offset。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _stable_id(value: str, location: str, offset: int) -> UUID:
    return UUID(hashlib.sha256(f"{value}:{location}:{offset}".encode()).hexdigest()[:32])


# 1. 输入：调用方传入的 findings。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 list[PrivacyFinding]；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _deduplicate(findings: Iterable[PrivacyFinding]) -> list[PrivacyFinding]:
    seen: set[tuple[str, str]] = set()
    result: list[PrivacyFinding] = []
    for finding in findings:
        key = (finding.category, finding.value_fingerprint)
        if key not in seen:
            seen.add(key)
            result.append(finding)
    return result
