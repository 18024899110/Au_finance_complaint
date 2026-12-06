"""Validate renderer-candidate evidence without activating an export renderer.

The report is deliberately fail-closed: a candidate can only be recommended for a human approval
checkpoint after every required evidence item has been captured.  This script does not pull images,
change Docker configuration, or modify runtime capability state.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REQUIRED_EVIDENCE = (
    "exact_image_reference",
    "platform",
    "license",
    "font_manifest",
    "security_scan",
    "no_network_render",
    "docx_fixture",
    "pdf_fixture",
    "deterministic_metadata",
    "crash_retry_publish",
)


@dataclass(frozen=True)
class CandidateResult:
    candidate_id: str
    eligible: bool
    missing: tuple[str, ...]


# 1. 输入：调用方传入的 matrix。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[CandidateResult, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def evaluate(matrix: dict[str, Any]) -> tuple[CandidateResult, ...]:
    """Return explicit missing evidence for every declared candidate."""

    candidates = matrix.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("matrix must contain at least one candidate")

    results: list[CandidateResult] = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            raise ValueError("each candidate must be an object")
        candidate_id = candidate.get("candidate_id")
        evidence = candidate.get("evidence")
        if not isinstance(candidate_id, str) or not candidate_id:
            raise ValueError("candidate_id is required")
        if not isinstance(evidence, dict):
            raise ValueError(f"candidate {candidate_id} requires an evidence object")
        missing = tuple(key for key in REQUIRED_EVIDENCE if evidence.get(key) != "verified")
        results.append(CandidateResult(candidate_id, not missing, missing))
    return tuple(results)


# 1. 输入：调用方传入的 matrix、results。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def render_report(matrix: dict[str, Any], results: tuple[CandidateResult, ...]) -> str:
    lines = [
        "# Export Renderer Candidate Evaluation",
        "",
        "This report is pre-approval evidence only. It does not enable an export renderer.",
        "",
        "| Candidate | Result | Missing evidence |",
        "| --- | --- | --- |",
    ]
    for result in results:
        status = "eligible_for_human_approval" if result.eligible else "not_eligible"
        missing = ", ".join(result.missing) if result.missing else "none"
        lines.append(f"| `{result.candidate_id}` | `{status}` | {missing} |")

    lines.extend(
        [
            "",
            "## Activation rule",
            "",
            "Only a separately approved candidate with all evidence verified may proceed to the "
            "Plan 06 human approval checkpoint. A successful evaluation script run is not an "
            "activation decision.",
            "",
            "## Matrix identity",
            "",
            f"- Matrix version: `{matrix.get('matrix_version', 'unknown')}`",
            f"- Evaluation date: `{matrix.get('evaluation_date', 'unknown')}`",
        ]
    )
    return "\n".join(lines) + "\n"


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    matrix = json.loads(args.matrix.read_text(encoding="utf-8"))
    results = evaluate(matrix)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render_report(matrix, results), encoding="utf-8")
    return 0 if any(result.eligible for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
