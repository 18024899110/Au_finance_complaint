"""Fail-closed hybrid detector: deterministic masking precedes local NER."""

from collections.abc import Mapping
from typing import Protocol, cast

from packages.privacy.australian_identifiers import AustralianIdentifierRecognizer
from packages.schemas.experience import (
    MinimizedExperienceInput,
    PrivacyDetectionResult,
    PrivacyDetectorPolicy,
    PrivacyFinding,
    PrivacyRiskLevel,
)


class LocalNerProvider(Protocol):
    # 1. 输入：调用方传入的 self、masked_text。
    # 2. 逻辑：检测输入中的风险、PII 或异常，并遵守 LocalNerProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[PrivacyFinding, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def detect_entities(self, *, masked_text: str) -> tuple[PrivacyFinding, ...]: ...


class PrivacyDetectorUnavailable(RuntimeError):
    """Raised when an evaluated local NER bundle is not available."""


class HybridPrivacyDetector:
    # 1. 输入：调用方传入的 self、recognizer、local_ner。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 HybridPrivacyDetector 所属的业务约束。
    # 3. 输出：通过副作用完成受控操作；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def __init__(self, *, recognizer: AustralianIdentifierRecognizer, local_ner: LocalNerProvider | None):
        self._recognizer = recognizer
        self._local_ner = local_ner

    # 1. 输入：调用方传入的 self、minimized_input、policy。
    # 2. 逻辑：检测输入中的风险、PII 或异常，并遵守 HybridPrivacyDetector 所属的业务约束。
    # 3. 输出：返回签名约定的 PrivacyDetectionResult；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def detect(
        self, *, minimized_input: MinimizedExperienceInput, policy: PrivacyDetectorPolicy
    ) -> PrivacyDetectionResult:
        if self._local_ner is None:
            raise PrivacyDetectorUnavailable("evaluated local NER provider is required")
        flattened = _flatten_projection(minimized_input.model_dump(mode="json"))
        deterministic: list[PrivacyFinding] = []
        for location, text in flattened:
            deterministic.extend(self._recognizer.detect(text=text, location_prefix=location))
        masked = _mask_projection(minimized_input.model_dump(mode="json"), deterministic)
        ner_findings: tuple[PrivacyFinding, ...] = ()
        masked_flattened = _flatten_projection(masked)
        ner_text = " ".join(text for _, text in masked_flattened)
        ner_findings = await self._local_ner.detect_entities(masked_text=ner_text)
        findings = _merge_findings((*deterministic, *ner_findings))
        hard_blocked = any(
            finding.hard_block or (
                finding.category in policy.hard_block_categories
                and finding.severity in {PrivacyRiskLevel.HIGH, PrivacyRiskLevel.CRITICAL}
            )
            for finding in findings
        )
        return PrivacyDetectionResult(
            snapshot_id=minimized_input.snapshot_id,
            masked_projection=cast(dict[str, object], masked),
            findings=tuple(findings),
            detector_bundle_hash=policy.deterministic_ruleset_hash,
            hard_blocked=hard_blocked,
        )


# 1. 输入：调用方传入的 value、prefix。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 list[tuple[str, str]]；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _flatten_projection(value: object, prefix: str = "root") -> list[tuple[str, str]]:
    if isinstance(value, str):
        return [(prefix, value)]
    if isinstance(value, Mapping):
        result: list[tuple[str, str]] = []
        for key, child in value.items():
            result.extend(_flatten_projection(child, f"{prefix}.{key}"))
        return result
    if isinstance(value, (list, tuple)):
        result = []
        for index, child in enumerate(value):
            result.extend(_flatten_projection(child, f"{prefix}.{index}"))
        return result
    return []


# 1. 输入：调用方传入的 value、findings。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 object；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _mask_projection(value: object, findings: list[PrivacyFinding]) -> object:
    # The first implementation masks complete string leaves when a finding points to that leaf.
    # It is deliberately conservative: false masking is preferable to publishing an identifier.
    locations = {finding.location_code.rsplit(":", 1)[0] for finding in findings}

    # 1. 输入：调用方传入的 node、prefix。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
    # 3. 输出：返回签名约定的 object；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def mask(node: object, prefix: str) -> object:
        if isinstance(node, str):
            return "[REDACTED]" if prefix in locations else node
        if isinstance(node, dict):
            return {key: mask(child, f"{prefix}.{key}") for key, child in node.items()}
        if isinstance(node, list):
            return [mask(child, f"{prefix}.{index}") for index, child in enumerate(node)]
        return node

    return mask(value, "root")


# 1. 输入：调用方传入的 findings。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 list[PrivacyFinding]；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _merge_findings(findings: tuple[PrivacyFinding, ...]) -> list[PrivacyFinding]:
    unique: dict[tuple[str, str], PrivacyFinding] = {}
    for finding in findings:
        key = (finding.category, finding.value_fingerprint)
        current = unique.get(key)
        if current is None or finding.severity.value > current.severity.value:
            unique[key] = finding
    return list(unique.values())
