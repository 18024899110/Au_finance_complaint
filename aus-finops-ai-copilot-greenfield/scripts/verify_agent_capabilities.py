"""Run the evidence-bound Agent capability checks for one implemented plan."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def main() -> int:
    parser = argparse.ArgumentParser(description="Verify governed Agent capability gates")
    parser.add_argument("--required-plan", required=True, choices=("06",))
    args = parser.parse_args()
    base_temp = ROOT / "artifacts" / "private" / f"capability-plan{args.required_plan}-pytest-{uuid4().hex}"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--basetemp",
            str(base_temp),
            "tests/unit/agent_harness/test_plan06_activation.py",
            "tests/unit/worker/agent/test_plan06_activation.py",
        ],
        cwd=ROOT,
        check=False,
    )
    if result.returncode:
        return result.returncode
    print("Plan 06 capability checks passed; ordinary development activation remains disabled.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
