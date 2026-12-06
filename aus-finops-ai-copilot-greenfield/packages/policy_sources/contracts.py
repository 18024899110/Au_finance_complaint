"""Narrow, content-free contracts for approved official-policy fetches."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ApprovedOfficialSource(BaseModel):
    """A worker-supplied approved allowlist version, never a model-provided URL."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: UUID
    scope_kind: Literal["platform"] = "platform"
    config_version: str = Field(min_length=1)
    https_origin: str = Field(pattern=r"^https://", min_length=9)
    path_prefixes: tuple[str, ...] = Field(min_length=1)
    entrypoint_url: str = Field(pattern=r"^https://", min_length=9)
    expected_content_types: tuple[str, ...] = Field(min_length=1)


class ConditionalFetchHeaders(BaseModel):
    """Non-content validators from the last immutable sync receipt."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    if_none_match: str | None = Field(default=None, min_length=1)
    if_modified_since: datetime | None = None


class ProtectedConditionalEtag(BaseModel):
    """An opaque ETag encrypted for the official-sync Worker only."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ciphertext: str = Field(min_length=1)
    key_ref: str = Field(min_length=1)
    fingerprint: str = Field(min_length=1)


@runtime_checkable
class ConditionalEtagProtector(Protocol):
    """Protects source ETags without exposing the raw validator to persistence callers."""

    # 1. 输入：调用方传入的 self、etag。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 ConditionalEtagProtector 所属的业务约束。
    # 3. 输出：返回签名约定的 ProtectedConditionalEtag；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def seal(self, *, etag: str) -> ProtectedConditionalEtag: ...

    # 1. 输入：调用方传入的 self、protected。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 ConditionalEtagProtector 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def open(self, *, protected: ProtectedConditionalEtag) -> str: ...


class OfficialFetchLimits(BaseModel):
    """An approved bounded network and storage budget for one fetch."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    maximum_bytes: int = Field(ge=1)
    connect_timeout_ms: int = Field(ge=1)
    total_timeout_ms: int = Field(ge=1)
    maximum_redirects: int = Field(ge=0)


class OfficialFetchResult(BaseModel):
    """Metadata plus an opaque quarantine reference, never a response body or object key."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    final_url: str = Field(pattern=r"^https://", min_length=9)
    status_code: int = Field(ge=100, le=599)
    content_type: str = Field(min_length=1)
    body_stream_ref: UUID | None
    not_modified: bool
    content_length: int | None = Field(default=None, ge=0)
    etag_fingerprint: str | None = Field(default=None, min_length=1)
    protected_etag: ProtectedConditionalEtag | None = None
    last_modified: datetime | None = None

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 OfficialFetchResult 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialFetchResult；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def body_reference_matches_response(self) -> OfficialFetchResult:
        if self.not_modified:
            if self.status_code != 304 or self.body_stream_ref is not None:
                raise ValueError("a not-modified result must be HTTP 304 without a body stream")
        elif self.status_code != 200 or self.body_stream_ref is None:
            raise ValueError("a fetched result must be HTTP 200 with a body stream reference")
        if self.protected_etag is not None and self.etag_fingerprint != self.protected_etag.fingerprint:
            raise ValueError("protected ETag and fingerprint must agree")
        return self


class PinnedHttpRequest(BaseModel):
    """Internal request after SSRF policy has validated and pinned the connect address."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    request_url: str = Field(pattern=r"^https://", min_length=9)
    connect_address: str = Field(min_length=1)
    tls_server_name: str = Field(min_length=1)
    headers: tuple[tuple[str, str], ...] = ()
    connect_timeout_ms: int = Field(ge=1)
    total_timeout_ms: int = Field(ge=1)


class HttpResponseMetadata(BaseModel):
    """Transport response metadata before body streaming; it contains no body bytes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status_code: int = Field(ge=100, le=599)
    headers: tuple[tuple[str, str], ...] = ()


@runtime_checkable
class HttpResponseStream(Protocol):
    """A closeable, transport-neutral async response stream for deterministic provider tests."""

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 HttpResponseStream 所属的业务约束。
    # 3. 输出：返回签名约定的 HttpResponseMetadata；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @property
    def metadata(self) -> HttpResponseMetadata: ...

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 HttpResponseStream 所属的业务约束。
    # 3. 输出：返回签名约定的 AsyncIterator[bytes]；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def iter_bytes(self) -> AsyncIterator[bytes]: ...

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 HttpResponseStream 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def aclose(self) -> None: ...


@runtime_checkable
class HttpRequester(Protocol):
    """The injectable transport receives only an already-pinned internal request."""

    # 1. 输入：调用方传入的 self、request。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 HttpRequester 所属的业务约束。
    # 3. 输出：返回签名约定的 HttpResponseStream；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def send(self, *, request: PinnedHttpRequest) -> HttpResponseStream: ...


@runtime_checkable
class PublicDnsResolver(Protocol):
    """Resolves every requested host immediately before its pinned connection."""

    # 1. 输入：调用方传入的 self、host。
    # 2. 逻辑：解析并确定领域结论，并遵守 PublicDnsResolver 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def resolve(self, *, host: str) -> tuple[str, ...]: ...


@runtime_checkable
class BoundedQuarantineWriteSession(Protocol):
    """A write-only temporary object that returns only an opaque committed reference."""

    # 1. 输入：调用方传入的 self、chunk。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 BoundedQuarantineWriteSession 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def write(self, chunk: bytes) -> None: ...

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 BoundedQuarantineWriteSession 所属的业务约束。
    # 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def complete(self) -> UUID: ...

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 BoundedQuarantineWriteSession 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def abort(self) -> None: ...


@runtime_checkable
class BoundedQuarantineSessionFactory(Protocol):
    """Creates a storage-enforced bounded session without exposing an object-storage key."""

    # 1. 输入：调用方传入的 self、maximum_bytes。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 BoundedQuarantineSessionFactory 所属的业务约束。
    # 3. 输出：返回签名约定的 BoundedQuarantineWriteSession；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def open_session(self, *, maximum_bytes: int) -> BoundedQuarantineWriteSession: ...


@runtime_checkable
class PolicySourceProvider(Protocol):
    """Fetches only a previously approved source under caller-provided bounds."""

    # 1. 输入：调用方传入的 self、approved_source、conditional、limits。
    # 2. 逻辑：从已批准来源获取受控内容，并遵守 PolicySourceProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialFetchResult；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def fetch(
        self,
        *,
        approved_source: ApprovedOfficialSource,
        conditional: ConditionalFetchHeaders,
        limits: OfficialFetchLimits,
    ) -> OfficialFetchResult: ...
