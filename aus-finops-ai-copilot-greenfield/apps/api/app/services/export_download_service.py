"""Authorize immutable export artifact downloads without exposing object storage."""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.export import ExportArtifact, ExportDownloadGrant, ExportDownloadReceipt
from apps.api.app.repositories.export_repository import ExportRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor, ResourceType
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.export_eligibility_service import ExportEligibilityService
from packages.schemas.drafts import ExportFormat, ShortLivedDownloadGrant


class ArtifactObjectStore(Protocol):
    """The implementation accepts only opaque object references from persisted artifacts."""

    # 1. 输入：调用方传入的 self、object_ref。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ArtifactObjectStore 所属的业务约束。
    # 3. 输出：返回签名约定的 bytes；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def read(self, *, object_ref: str) -> bytes: ...


@dataclass(frozen=True, slots=True)
class DownloadGrantPolicy:
    """An evaluated, versioned policy is injected instead of a hidden default TTL."""

    configuration_ref: str
    configuration_hash: str
    lifetime: timedelta

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DownloadGrantPolicy 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __post_init__(self) -> None:
        if not self.configuration_ref:
            raise ValueError("download grant configuration reference is required")
        if len(self.configuration_hash) != 64:
            raise ValueError("download grant configuration hash is required")
        if self.lifetime <= timedelta(0):
            raise ValueError("download grant lifetime must be positive")


@dataclass(frozen=True, slots=True)
class AuthorizedArtifactStream:
    content_type: str
    filename: str
    content_length: int
    _content: bytes

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AuthorizedArtifactStream 所属的业务约束。
    # 3. 输出：返回签名约定的 AsyncIterator[bytes]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def iter_bytes(self) -> AsyncIterator[bytes]:
        yield self._content


class ExportDownloadService:
    # 1. 输入：调用方传入的 self、session、object_store、policy、clock。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportDownloadService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(
        self,
        session: AsyncSession,
        *,
        object_store: ArtifactObjectStore,
        policy: DownloadGrantPolicy,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._session = session
        self._repository = ExportRepository(session)
        self._authorization = AuthorizationService(SecurityRepository(session))
        self._eligibility = ExportEligibilityService(session)
        self._audit = AuditService(session)
        self._objects = object_store
        self._policy = policy
        self._clock = clock or (lambda: datetime.now(UTC))

    # 1. 输入：调用方传入的 self、actor、artifact_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportDownloadService 所属的业务约束。
    # 3. 输出：返回签名约定的 ShortLivedDownloadGrant；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def authorize_download(
        self, *, actor: AuthorizedActor, artifact_id: UUID
    ) -> ShortLivedDownloadGrant:
        async with self._transaction():
            artifact = await self._artifact_for_actor(actor=actor, artifact_id=artifact_id)
            await self._authorize_current_artifact(actor=actor, artifact=artifact)
            plaintext_grant = secrets.token_urlsafe(32)
            now = self._now()
            grant = ExportDownloadGrant(
                grant_id=uuid4(),
                tenant_id=artifact.tenant_id,
                artifact_id=artifact.artifact_id,
                actor_id=actor.actor_id,
                approval_decision_id=artifact.approval_decision_id,
                token_hash=_token_hash(plaintext_grant),
                expires_at=now + self._policy.lifetime,
                status="active",
                version=1,
            )
            self._repository.add_download_grant(grant)
            await self._audit.record(
                AuditEvent(
                    tenant_id=artifact.tenant_id,
                    actor=actor,
                    action="export.download_grant.created",
                    object_type="export_artifact",
                    object_id=str(artifact.artifact_id),
                    data_classification="case_metadata",
                    before_summary=None,
                    after_summary={"grant_id": str(grant.grant_id)},
                    metadata={
                        "configuration_hash": self._policy.configuration_hash,
                        "configuration_ref": self._policy.configuration_ref,
                        "expires_at": grant.expires_at.isoformat(),
                    },
                )
            )
            await self._session.flush()
            return ShortLivedDownloadGrant(
                grant_id=grant.grant_id,
                plaintext_grant=plaintext_grant,
                expires_at=grant.expires_at,
            )

    # 1. 输入：调用方传入的 self、actor、plaintext_grant、byte_range。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportDownloadService 所属的业务约束。
    # 3. 输出：返回签名约定的 AuthorizedArtifactStream；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def stream_download(
        self,
        *,
        actor: AuthorizedActor,
        plaintext_grant: str,
        byte_range: tuple[int, int] | None = None,
    ) -> AuthorizedArtifactStream:
        denial: AuthorizationDenied | None = None
        stream: AuthorizedArtifactStream | None = None
        async with self._transaction():
            grant = await self._repository.grant_by_token_hash(
                token_hash=_token_hash(plaintext_grant)
            )
            if grant is None or grant.tenant_id != actor.tenant_id or grant.actor_id != actor.actor_id:
                raise AuthorizationDenied("Download grant is unavailable")
            artifact = await self._repository.artifact_for_scope(
                tenant_id=actor.tenant_id, artifact_id=grant.artifact_id
            )
            if artifact is None:
                raise AuthorizationDenied("Download artifact is unavailable")
            try:
                if grant.status != "active" or _as_utc(grant.expires_at) <= self._now():
                    raise AuthorizationDenied("Download grant is no longer active")
                await self._authorize_current_artifact(actor=actor, artifact=artifact)
                if grant.approval_decision_id != artifact.approval_decision_id:
                    raise AuthorizationDenied("Download grant approval is stale")
                content = await self._objects.read(object_ref=artifact.object_ref)
                if len(content) != artifact.size_bytes or _content_hash(content) != artifact.checksum:
                    raise AuthorizationDenied("Export artifact integrity check failed")
                selected = _select_range(content, byte_range)
            except AuthorizationDenied:
                await self._record_receipt(actor=actor, artifact=artifact, result="denied")
                denial = AuthorizationDenied("Download is no longer authorized")
            else:
                await self._record_receipt(actor=actor, artifact=artifact, result="granted")
                stream = AuthorizedArtifactStream(
                    content_type=_content_type(artifact),
                    filename=_filename(artifact),
                    content_length=len(selected),
                    _content=selected,
                )
        if denial is not None:
            raise denial
        assert stream is not None
        return stream

    # 1. 输入：调用方传入的 self、actor、artifact_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportDownloadService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExportArtifact；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _artifact_for_actor(
        self, *, actor: AuthorizedActor, artifact_id: UUID
    ) -> ExportArtifact:
        artifact = await self._repository.artifact_for_scope(
            tenant_id=actor.tenant_id, artifact_id=artifact_id
        )
        if artifact is None:
            raise AuthorizationDenied("Export artifact is unavailable")
        return artifact

    # 1. 输入：调用方传入的 self、actor、artifact。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportDownloadService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _authorize_current_artifact(
        self, *, actor: AuthorizedActor, artifact: ExportArtifact
    ) -> None:
        draft = await self._repository.draft_for_scope(
            tenant_id=actor.tenant_id, draft_version_id=artifact.draft_version_id
        )
        if draft is None or draft.content_hash != artifact.content_hash:
            raise AuthorizationDenied("Export artifact is stale")
        await self._authorization.require(
            actor, Permission.EXPORT_READ, ResourceRef(ResourceType.CASE, draft.case_id)
        )
        proof = await self._eligibility.assert_approved_target(
            tenant_id=actor.tenant_id,
            draft_version_id=draft.draft_version_id,
            expected_content_hash=artifact.content_hash,
            expected_approval_decision_id=artifact.approval_decision_id,
            require_export_enabled=False,
        )
        if proof.approval_decision_id != artifact.approval_decision_id:
            raise AuthorizationDenied("Export artifact approval is stale")

    # 1. 输入：调用方传入的 self、actor、artifact、result。
    # 2. 逻辑：写入审计或领域事件记录，并遵守 ExportDownloadService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _record_receipt(
        self, *, actor: AuthorizedActor, artifact: ExportArtifact, result: str
    ) -> None:
        proof_material = f"{actor.actor_id}:{artifact.artifact_id}:{artifact.checksum}:{result}"
        self._repository.add_download_receipt(
            ExportDownloadReceipt(
                receipt_id=uuid4(),
                tenant_id=artifact.tenant_id,
                artifact_id=artifact.artifact_id,
                actor_id=actor.actor_id,
                authorization_proof_hash=_content_hash(proof_material.encode("ascii")),
                result=result,
            )
        )
        await self._audit.record(
            AuditEvent(
                tenant_id=artifact.tenant_id,
                actor=actor,
                action=f"export.download.{result}",
                object_type="export_artifact",
                object_id=str(artifact.artifact_id),
                data_classification="case_metadata",
                before_summary=None,
                after_summary={"result": result},
                metadata={"checksum": artifact.checksum},
            )
        )

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportDownloadService 所属的业务约束。
    # 3. 输出：返回签名约定的 datetime；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            raise ValueError("download clock must be timezone-aware")
        return value

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportDownloadService 所属的业务约束。
    # 3. 输出：返回签名约定的 AsyncIterator[None]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[None]:
        if self._session.in_transaction():
            async with self._session.begin_nested():
                yield
            return
        async with self._session.begin():
            yield


# 1. 输入：调用方传入的 plaintext_grant。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _token_hash(plaintext_grant: str) -> str:
    return _content_hash(plaintext_grant.encode("ascii"))


# 1. 输入：调用方传入的 content。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _content_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 datetime；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _as_utc(value: datetime) -> datetime:
    """SQLite drops timezone offsets despite the model's timezone-aware column."""

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


# 1. 输入：调用方传入的 content、byte_range。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bytes；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _select_range(content: bytes, byte_range: tuple[int, int] | None) -> bytes:
    if byte_range is None:
        return content
    start, end = byte_range
    if start < 0 or end < start or end >= len(content):
        raise ValueError("invalid artifact byte range")
    return content[start : end + 1]


# 1. 输入：调用方传入的 artifact。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _content_type(artifact: ExportArtifact) -> str:
    try:
        export_format = ExportFormat(artifact.format)
    except ValueError as error:
        raise AuthorizationDenied("Export artifact format is unavailable") from error
    return {
        ExportFormat.DOCX: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ExportFormat.PDF: "application/pdf",
    }[export_format]


# 1. 输入：调用方传入的 artifact。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _filename(artifact: ExportArtifact) -> str:
    return f"draft-{artifact.draft_version_id}.{artifact.format}"
