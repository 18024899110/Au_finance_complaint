"""Integrity checks for non-activating experience evaluation reports."""

from __future__ import annotations

import hashlib
import json

from packages.goldset.experience.contracts import ExperienceEvaluationReport


# 1. 输入：调用方传入的 report。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def report_payload_hash(report: ExperienceEvaluationReport) -> str:
    payload = report.model_dump(mode="json", exclude={"report_hash", "signature_ref"})
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


# 1. 输入：调用方传入的 report。
# 2. 逻辑：校验数据、完整性或安全边界，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def verify_report_integrity(report: ExperienceEvaluationReport) -> bool:
    return report.activation_eligible is False and report.report_hash == report_payload_hash(report)
