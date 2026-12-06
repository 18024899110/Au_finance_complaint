"""Fail-closed entry points for the separately deployed runtime processes."""

from __future__ import annotations

import argparse
from enum import StrEnum


class RuntimeProcess(StrEnum):
    ATTACHMENT_PROCESSING = "attachment-processing"
    MILVUS_WORKER = "milvus-worker"
    OUTBOX_DISPATCHER = "outbox-dispatcher"
    RUN_WATCHDOG = "run-watchdog"
    AGENT_INTERACTIVE = "agent-interactive"
    AGENT_BACKGROUND = "agent-background"


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 argparse.Namespace；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("process", choices=[value.value for value in RuntimeProcess])
    parser.add_argument("--queue")
    return parser.parse_args()


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def main() -> int:
    args = parse_args()
    if args.process == RuntimeProcess.ATTACHMENT_PROCESSING:
        from apps.worker.worker.attachment_process import run_attachment_processing_worker

        return run_attachment_processing_worker()
    if args.process == RuntimeProcess.MILVUS_WORKER:
        from apps.milvus_worker.process import run_milvus_worker

        return run_milvus_worker()
    # Activation is intentionally unavailable until the experiment report is approved and persisted.
    raise RuntimeError(f"{args.process} is disabled: runtime.reliability is not active")


if __name__ == "__main__":
    raise SystemExit(main())
