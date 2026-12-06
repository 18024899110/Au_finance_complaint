"""Explicit, fail-closed composition for official policy synchronization."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from apps.api.app.schemas.runtime_configuration import RuntimeReliabilityConfig
from apps.worker.worker.policy.official_ingestion import (
    DocumentOcr,
    DocumentSanitizer,
    MalwareScanner,
    OfficialQuarantineContentPort,
    OfficialSnapshotMetadataProvider,
    OfficialSourceIngestionConfig,
    OfficialSourceSafeIngestionAdapter,
    Plan03OfficialSourceSafetyPipeline,
)
from apps.worker.worker.policy.sync_runner import (
    OfficialSyncLease,
    OfficialSyncProcessingResult,
    OfficialSyncRunner,
    OfficialSyncRunnerConfig,
)
from apps.worker.worker.policy.tasks import configure_official_sync_runner
from apps.worker.worker.services.postgres_official_sync_port import PostgresOfficialSyncPort
from packages.file_safety.clamav_client import ClamAvClient
from packages.file_safety.ocr_client import OcrClient
from packages.file_safety.sanitizer_client import SanitizerClient
from packages.ingestion.chunk_config import ChunkingConfig
from packages.ingestion.parent_child_chunker import ParentChildChunker, Tokenizer
from packages.ingestion.safe_document_parser import SafeDocumentParser
from packages.ingestion.untrusted_content import UntrustedContentConfig
from packages.policy_sources.contracts import (
    ApprovedOfficialSource,
    BoundedQuarantineSessionFactory,
    HttpRequester,
    OfficialFetchLimits,
    OfficialFetchResult,
    PublicDnsResolver,
)
from packages.policy_sources.etag_protection import FernetConditionalEtagProtector
from packages.policy_sources.http_provider import ApprovedSourceHttpProvider


class OfficialSyncQuarantinePort(
    OfficialQuarantineContentPort, BoundedQuarantineSessionFactory, Protocol
):
    """One privileged adapter for opaque fetch quarantine and Plan 03 processing."""


@dataclass(frozen=True, slots=True)
class OfficialSyncSafetyConfig:
    clamav_host: str
    clamav_port: int
    clamav_timeout_seconds: float
    sanitizer_base_url: str
    sanitizer_timeout_seconds: float
    ocr_base_url: str
    ocr_timeout_seconds: float
    preprocessing_config_version: str
    untrusted_content: UntrustedContentConfig

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncSafetyConfig 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __post_init__(self) -> None:
        if not self.clamav_host.strip() or self.clamav_port <= 0 or self.clamav_timeout_seconds <= 0:
            raise ValueError("ClamAV configuration must be explicit and positive")
        if not self.sanitizer_base_url.strip() or self.sanitizer_timeout_seconds <= 0:
            raise ValueError("sanitizer configuration must be explicit and positive")
        if not self.ocr_base_url.strip() or self.ocr_timeout_seconds <= 0:
            raise ValueError("OCR configuration must be explicit and positive")
        if not self.preprocessing_config_version.strip():
            raise ValueError("preprocessing configuration version is required")


@dataclass(frozen=True, slots=True)
class OfficialSyncCompositionConfig:
    database_url: str
    worker_id: str
    etag_fernet_key: str
    etag_key_ref: str
    runtime_reliability: RuntimeReliabilityConfig
    fetch_limits: OfficialFetchLimits
    chunking: ChunkingConfig
    safety: OfficialSyncSafetyConfig

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncCompositionConfig 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __post_init__(self) -> None:
        if not self.database_url.strip() or not self.worker_id.strip():
            raise ValueError("official sync database URL and worker ID are required")
        if not self.etag_fernet_key.strip() or not self.etag_key_ref.strip():
            raise ValueError("worker-only official sync ETag key configuration is required")


@dataclass(frozen=True, slots=True)
class OfficialSyncCompositionDependencies:
    """Deployment-owned adapters; no ambient proxy or automatic discovery is allowed."""

    quarantine: OfficialSyncQuarantinePort
    dns_resolver: PublicDnsResolver
    pinned_http_requester: HttpRequester
    snapshot_metadata: OfficialSnapshotMetadataProvider
    tokenizer: Tokenizer


@dataclass(slots=True)
class OfficialSyncRuntime:
    """Live worker components, with an explicit lifecycle for the created DB engine."""

    runner: OfficialSyncRunner
    engine: AsyncEngine

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialSyncRuntime 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def dispose(self) -> None:
        await self.engine.dispose()


class _SessionScopedOfficialIngestion:
    """Creates one database session per task; a Celery process never shares an AsyncSession."""

    # 1. 输入：调用方传入的 self、sessions、safety_pipeline、chunker、snapshot_metadata、config。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 _SessionScopedOfficialIngestion 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        sessions: async_sessionmaker[AsyncSession],
        safety_pipeline: Plan03OfficialSourceSafetyPipeline,
        chunker: ParentChildChunker,
        snapshot_metadata: OfficialSnapshotMetadataProvider,
        config: OfficialSourceIngestionConfig,
    ) -> None:
        self._sessions = sessions
        self._safety_pipeline = safety_pipeline
        self._chunker = chunker
        self._snapshot_metadata = snapshot_metadata
        self._config = config

    # 1. 输入：调用方传入的 self、lease、source、fetched、is_cancelled。
    # 2. 逻辑：处理一个受控的后台作业，并遵守 _SessionScopedOfficialIngestion 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialSyncProcessingResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def process_fetched(
        self,
        *,
        lease: OfficialSyncLease,
        source: ApprovedOfficialSource,
        fetched: OfficialFetchResult,
        is_cancelled: Callable[[], Awaitable[bool]],
    ) -> OfficialSyncProcessingResult:
        async with self._sessions() as session:
            return await OfficialSourceSafeIngestionAdapter(
                session=session,
                safety_pipeline=self._safety_pipeline,
                chunker=self._chunker,
                snapshot_metadata=self._snapshot_metadata,
                config=self._config,
            ).process_fetched(
                lease=lease,
                source=source,
                fetched=fetched,
                is_cancelled=is_cancelled,
            )

    # 1. 输入：调用方传入的 self、fetched。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 _SessionScopedOfficialIngestion 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def discard_fetched(self, *, fetched: OfficialFetchResult) -> None:
        if fetched.body_stream_ref is not None:
            await self._safety_pipeline.discard_quarantine(body_stream_ref=fetched.body_stream_ref)


# 1. 输入：调用方传入的 config、dependencies。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 OfficialSyncRuntime；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def configure_official_sync_worker(
    *,
    config: OfficialSyncCompositionConfig,
    dependencies: OfficialSyncCompositionDependencies,
) -> OfficialSyncRuntime:
    """Build and register the official sync task from explicit Worker-only dependencies.

    This deliberately does not read environment variables or construct an unrestricted HTTP
    client. Deployment code must provide the restricted storage, DNS and pinned TLS adapters.
    """

    etag_protector = FernetConditionalEtagProtector(
        key=config.etag_fernet_key,
        key_ref=config.etag_key_ref,
    )
    engine = create_async_engine(config.database_url, pool_pre_ping=True)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    safety_pipeline = Plan03OfficialSourceSafetyPipeline(
        quarantine=dependencies.quarantine,
        malware_scanner=_clamav(config.safety),
        sanitizer=_sanitizer(config.safety),
        ocr=_ocr(config.safety),
        parser=SafeDocumentParser(),
        preprocessing_config_version=config.safety.preprocessing_config_version,
        untrusted_content_config=config.safety.untrusted_content,
    )
    ingestion = _SessionScopedOfficialIngestion(
        sessions=sessions,
        safety_pipeline=safety_pipeline,
        chunker=ParentChildChunker(tokenizer=dependencies.tokenizer),
        snapshot_metadata=dependencies.snapshot_metadata,
        config=OfficialSourceIngestionConfig(chunking=config.chunking),
    )
    runner = OfficialSyncRunner(
        repository=PostgresOfficialSyncPort(sessions, etag_protector=etag_protector),
        provider=ApprovedSourceHttpProvider(
            resolver=dependencies.dns_resolver,
            requester=dependencies.pinned_http_requester,
            quarantine_sessions=dependencies.quarantine,
            etag_protector=etag_protector,
        ),
        ingestion=ingestion,
        worker_id=config.worker_id,
        config=OfficialSyncRunnerConfig.from_reliability(
            config.runtime_reliability,
            fetch_limits=config.fetch_limits,
        ),
        clock=lambda: datetime.now().astimezone(),
    )
    configure_official_sync_runner(runner)
    return OfficialSyncRuntime(runner=runner, engine=engine)


# 1. 输入：调用方传入的 config。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 MalwareScanner；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _clamav(config: OfficialSyncSafetyConfig) -> MalwareScanner:
    return ClamAvClient(
        host=config.clamav_host,
        port=config.clamav_port,
        timeout_seconds=config.clamav_timeout_seconds,
    )


# 1. 输入：调用方传入的 config。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DocumentSanitizer；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _sanitizer(config: OfficialSyncSafetyConfig) -> DocumentSanitizer:
    return SanitizerClient(
        base_url=config.sanitizer_base_url,
        timeout_seconds=config.sanitizer_timeout_seconds,
    )


# 1. 输入：调用方传入的 config。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DocumentOcr；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _ocr(config: OfficialSyncSafetyConfig) -> DocumentOcr:
    return OcrClient(base_url=config.ocr_base_url, timeout_seconds=config.ocr_timeout_seconds)
