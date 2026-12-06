"""Shared, content-free contracts for expired Run recovery."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID


class RecoveryRun(Protocol):
    """The minimal Run projection needed to decide a recovery outcome."""

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 RecoveryRun 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @property
    def status(self) -> str: ...

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 RecoveryRun 所属的业务约束。
    # 3. 输出：返回签名约定的 datetime | None；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @property
    def lease_expires_at(self) -> datetime | None: ...


@dataclass(frozen=True, slots=True)
class RecoveryRunSnapshot:
    run_id: UUID
    tenant_id: UUID
    case_id: UUID
    conversation_id: UUID
    turn_id: UUID
    attempt_no: int
    status: str
    lease_expires_at: datetime | None


@dataclass(frozen=True, slots=True)
class ExpiredRunLease:
    """A Watchdog-owned recovery lease for a single existing Run."""

    run_id: UUID
    version: int
    run: RecoveryRunSnapshot
