"""Validate a signed, non-activating historical-experience evaluation report."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pydantic import ValidationError

from packages.evaluation.experience.report import verify_report_integrity
from packages.goldset.experience.contracts import ExperienceEvaluationReport


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    try:
        report = ExperienceEvaluationReport.model_validate_json(
            args.report.read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError, ValidationError) as error:
        parser.error(f"invalid report: {error}")
    if not verify_report_integrity(report):
        parser.error("report hash or non-activation invariant is invalid")
    if report.signature_ref in {"", "unissued"}:
        parser.error("report does not contain a detached signature reference")
    print("valid non-activating experience evaluation report")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
