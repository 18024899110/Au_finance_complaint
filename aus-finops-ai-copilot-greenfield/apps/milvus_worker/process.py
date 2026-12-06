"""Fail-closed process entry point for the separately deployed Milvus Worker."""
from __future__ import annotations


class MilvusWorkerNotConfigured(RuntimeError):
    """Raised until evaluated configuration and an approved embedding adapter are installed."""


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：运行一个受控的工作单元，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def run_milvus_worker() -> int:
    """Refuse to consume jobs when the approved runtime composition is unavailable."""
    raise MilvusWorkerNotConfigured(
        "Milvus Worker is disabled until approved index configuration, Alias gates, "
        "credentials and embedding provider are available"
    )
