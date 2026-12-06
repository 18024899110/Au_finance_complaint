"""Explicit runtime configuration consumed by Worker process adapters.

Timing values intentionally have no defaults. Plan 02's reliability experiment and a versioned
configuration must supply them before a dispatcher is enabled.
"""

from dataclasses import dataclass
from datetime import timedelta

from apps.api.app.schemas.runtime_configuration import RuntimeReliabilityConfig


@dataclass(frozen=True, slots=True)
class OutboxDispatcherConfig:
    batch_size: int
    lease_duration: timedelta

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OutboxDispatcherConfig 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __post_init__(self) -> None:
        if self.batch_size <= 0:
            raise ValueError("batch_size must be positive")
        if self.lease_duration <= timedelta():
            raise ValueError("lease_duration must be positive")

    # 1. 输入：调用方传入的 cls、config。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OutboxDispatcherConfig 所属的业务约束。
    # 3. 输出：返回签名约定的 'OutboxDispatcherConfig'；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    @classmethod
    def from_reliability(cls, config: RuntimeReliabilityConfig) -> "OutboxDispatcherConfig":
        return cls(
            batch_size=config.outbox_batch_size,
            lease_duration=timedelta(seconds=config.dispatcher_lease_seconds),
        )
