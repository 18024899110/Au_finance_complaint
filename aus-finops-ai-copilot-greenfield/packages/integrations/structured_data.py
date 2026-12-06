"""Typed boundary for future transaction, CRM, and payment-system integrations."""
from __future__ import annotations

from enum import StrEnum
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, JsonValue, model_validator


class StructuredDataStatus(StrEnum):
    AVAILABLE = "available"
    NOT_CONFIGURED = "not_configured"


class StructuredDataReasonCode(StrEnum):
    NOT_CONFIGURED = "structured_data_not_configured"


class StructuredDataRequest(BaseModel):
    """Reserved request envelope; version one exposes no external-system query shape."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class StructuredDataRecord(BaseModel):
    """A future adapter's typed record, before Evidence Service validates it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_system: str
    provider_record_id: str
    fields: dict[str, JsonValue]


class StructuredDataResult(BaseModel):
    """Provider output that cannot represent an empty successful query."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: StructuredDataStatus
    reason_code: StructuredDataReasonCode | None = None
    records: tuple[StructuredDataRecord, ...] = ()

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：验证输入和业务约束，并遵守 StructuredDataResult 所属的业务约束。
    # 3. 输出：返回签名约定的 StructuredDataResult；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def validate_status(self) -> StructuredDataResult:
        if self.status is StructuredDataStatus.NOT_CONFIGURED:
            if self.reason_code is not StructuredDataReasonCode.NOT_CONFIGURED:
                raise ValueError("NOT_CONFIGURED requires the not-configured reason code")
            if self.records:
                raise ValueError("NOT_CONFIGURED cannot return records")
        elif self.reason_code is not None or not self.records:
            raise ValueError("AVAILABLE requires records and no unavailable reason code")
        return self


class StructuredDataProvider(Protocol):
    # 1. 输入：调用方传入的 self、tenant_id、case_id、request。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 StructuredDataProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 StructuredDataResult；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def query(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        request: StructuredDataRequest,
    ) -> StructuredDataResult: ...
