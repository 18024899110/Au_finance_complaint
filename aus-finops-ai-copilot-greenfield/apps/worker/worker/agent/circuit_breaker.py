"""Fail-closed Circuit Breaker adapter until the governed shared Redis store is composed."""

from __future__ import annotations


class UnavailableCircuitBreaker:
    # 1. 输入：调用方传入的 self、dependency_key、policy_version。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 UnavailableCircuitBreaker 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def allow(self, *, dependency_key: str, policy_version: str) -> bool:
        del dependency_key, policy_version
        return False

    # 1. 输入：调用方传入的 self、dependency_key、policy_version。
    # 2. 逻辑：写入审计或领域事件记录，并遵守 UnavailableCircuitBreaker 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def record_success(self, *, dependency_key: str, policy_version: str) -> None:
        del dependency_key, policy_version

    # 1. 输入：调用方传入的 self、dependency_key、policy_version、failure_threshold、reset_ms。
    # 2. 逻辑：写入审计或领域事件记录，并遵守 UnavailableCircuitBreaker 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def record_failure(
        self,
        *,
        dependency_key: str,
        policy_version: str,
        failure_threshold: int,
        reset_ms: int,
    ) -> None:
        del dependency_key, policy_version, failure_threshold, reset_ms
