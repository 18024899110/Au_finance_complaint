"""Validate the machine-readable final delivery status against its JUnit report."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from xml.etree import ElementTree

RESULT_PATTERN = re.compile(
    r"^(?P<tests>\d+) passed, 0 failed, 0 errors(?:, 0 skipped)?, "
    r"(?P<deselected>\d+) deselected$"
)


# 1. 输入：调用方传入的 status_path。
# 2. 逻辑：验证输入、报告或交付门禁，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def validate_status(status_path: Path) -> tuple[str, ...]:
    errors: list[str] = []
    try:
        status = json.loads(status_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return (f"cannot read status JSON: {error}",)
    if status.get("overall_status") != "not_ready_for_feature_activation":
        errors.append("overall_status must remain not_ready_for_feature_activation")
    if not status.get("pending_human_approval"):
        errors.append("pending_human_approval must not be empty")
    rules = status.get("rules", {})
    if rules.get("service_accounts_cannot_approve") is not True:
        errors.append("service account approval rule is not locked")
    if rules.get("unconfigured_capabilities_fail_closed") is not True:
        errors.append("fail-closed capability rule is not locked")
    evidence = status.get("evidence", {}).get("python_full_suite", {})
    result = evidence.get("result")
    junit_ref = evidence.get("junit")
    if not isinstance(result, str) or not isinstance(junit_ref, str):
        return tuple(errors + ["python_full_suite result and junit are required"])
    match = RESULT_PATTERN.fullmatch(result)
    if match is None:
        return tuple(errors + ["python_full_suite result has an unsupported format"])
    junit_path = status_path.resolve().parents[2] / junit_ref
    if not junit_path.is_file():
        return tuple(errors + [f"JUnit report does not exist: {junit_ref}"])
    try:
        root = ElementTree.parse(junit_path).getroot()
    except ElementTree.ParseError as error:
        return tuple(errors + [f"cannot parse JUnit report: {error}"])
    suite = root if root.tag == "testsuite" else root.find("testsuite")
    if suite is None:
        return tuple(errors + ["JUnit report has no testsuite element"])
    for name in ("tests", "failures", "errors", "skipped"):
        if suite.get(name) is None:
            errors.append(f"JUnit report is missing {name}")
    if suite.get("tests") != match.group("tests"):
        errors.append(f"JUnit tests={suite.get('tests')} does not match result={match.group('tests')}")
    for name in ("failures", "errors", "skipped"):
        if suite.get(name) != "0":
            errors.append(f"JUnit {name} must be 0, found {suite.get(name)}")
    return tuple(errors)


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("status", type=Path, nargs="?", default=Path("docs/validation/final-delivery-status.json"))
    args = parser.parse_args()
    errors = validate_status(args.status)
    if errors:
        for error in errors:
            print(f"[FAIL] {error}")
        return 1
    print(f"[PASS] final delivery status matches {args.status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
