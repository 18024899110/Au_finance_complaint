"""Explicit composition root for the isolated attachment-processing Worker."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from apps.worker.worker.services.attachment_processing_workspace import (
    AttachmentObjectClient,
    AttachmentProcessingWorkspace,
)
from apps.worker.worker.services.case_attachment_processor import CaseAttachmentProcessor
from apps.worker.worker.services.postgres_attachment_processing_ports import (
    AttachmentIndexConfiguration,
    PostgresAttachmentAuthorityPort,
    PostgresAttachmentSourcePort,
)
from apps.worker.worker.services.postgres_processing_job_port import PostgresProcessingJobPort
from apps.worker.worker.services.processing_job_runner import ProcessingJobRunner
from apps.worker.worker.tasks.attachment_processing import configure_attachment_processing_runner
from packages.file_safety.clamav_client import ClamAvClient
from packages.file_safety.ocr_client import OcrClient
from packages.file_safety.sanitizer_client import SanitizerClient
from packages.ingestion.chunk_config import ChunkingConfig
from packages.ingestion.parent_child_chunker import ParentChildChunker, Tokenizer
from packages.ingestion.safe_document_parser import SafeDocumentParser
from packages.ingestion.untrusted_content import UntrustedContentConfig


class WhitespaceTokenizer(Tokenizer):
    """Development tokenizer; exact chunk sizes remain versioned configuration inputs."""

    identity = "whitespace-v1"

    # 1. 输入：调用方传入的 self、text。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 WhitespaceTokenizer 所属的业务约束。
    # 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def count(self, text: str) -> int:
        return len(text.split())


@dataclass(frozen=True, slots=True)
class AttachmentProcessingCompositionConfig:
    database_url: str
    worker_id: str
    object_bucket: str
    work_root: Path
    clamav_host: str
    clamav_port: int
    clamav_timeout_seconds: float
    sanitizer_base_url: str
    sanitizer_timeout_seconds: float
    ocr_base_url: str
    ocr_timeout_seconds: float
    preprocessing_config_version: str
    chunking: ChunkingConfig
    untrusted_content: UntrustedContentConfig
    physical_collection: str
    embedding_config_version: str
    retrieval_config_version: str
    lease_seconds: int
    heartbeat_seconds: int
    worker_concurrency: int

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 AttachmentProcessingCompositionConfig 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __post_init__(self) -> None:
        if not self.database_url.strip() or not self.worker_id.strip() or not self.object_bucket.strip():
            raise ValueError("attachment processing database, worker and bucket are required")
        if (
            self.lease_seconds <= 0
            or self.heartbeat_seconds <= 0
            or self.heartbeat_seconds >= self.lease_seconds
            or self.worker_concurrency <= 0
        ):
            raise ValueError("attachment processing lease and heartbeat must be positive and ordered")
        if not self.preprocessing_config_version.strip() or not self.physical_collection.strip():
            raise ValueError("attachment processing versions and collection are required")


@dataclass(slots=True)
class AttachmentProcessingRuntime:
    engine: AsyncEngine
    runner: ProcessingJobRunner
    worker_concurrency: int

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 AttachmentProcessingRuntime 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def dispose(self) -> None:
        await self.engine.dispose()


# 1. 输入：调用方传入的 config、object_client。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AttachmentProcessingRuntime；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def configure_attachment_processing_worker(
    *,
    config: AttachmentProcessingCompositionConfig,
    object_client: AttachmentObjectClient,
) -> AttachmentProcessingRuntime:
    """Construct the Worker without reading ambient config or enabling any other process."""
    engine = create_async_engine(config.database_url, pool_pre_ping=True)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    workspace = AttachmentProcessingWorkspace(
        client=object_client, bucket=config.object_bucket, work_root=config.work_root
    )
    processor = CaseAttachmentProcessor(
        source=PostgresAttachmentSourcePort(sessions),
        input_port=workspace,
        malware_scanner=ClamAvClient(
            host=config.clamav_host,
            port=config.clamav_port,
            timeout_seconds=config.clamav_timeout_seconds,
        ),
        sanitizer=SanitizerClient(
            base_url=config.sanitizer_base_url,
            timeout_seconds=config.sanitizer_timeout_seconds,
        ),
        ocr=OcrClient(base_url=config.ocr_base_url, timeout_seconds=config.ocr_timeout_seconds),
        parser=SafeDocumentParser(),
        chunker=ParentChildChunker(tokenizer=WhitespaceTokenizer()),
        authority=PostgresAttachmentAuthorityPort(
            sessions=sessions,
            index_config=AttachmentIndexConfiguration(
                physical_collection=config.physical_collection,
                embedding_config_version=config.embedding_config_version,
                retrieval_config_version=config.retrieval_config_version,
                chunk_config_version=config.chunking.version,
            ),
            processing_config_version=config.preprocessing_config_version,
        ),
        sanitized_store=workspace,
        preprocessing_config_version=config.preprocessing_config_version,
        chunking_config=config.chunking,
        untrusted_content_config=config.untrusted_content,
    )
    runner = ProcessingJobRunner(
        repository=_session_processing_port(sessions),
        processor=processor,
        worker_id=config.worker_id,
        lease_duration=timedelta(seconds=config.lease_seconds),
        heartbeat_interval=timedelta(seconds=config.heartbeat_seconds),
        clock=lambda: datetime.now().astimezone(),
    )
    configure_attachment_processing_runner(runner)
    return AttachmentProcessingRuntime(
        engine=engine,
        runner=runner,
        worker_concurrency=config.worker_concurrency,
    )


# 1. 输入：调用方传入的 sessions。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 PostgresProcessingJobPort；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _session_processing_port(
    sessions: async_sessionmaker[AsyncSession],
) -> PostgresProcessingJobPort:
    return PostgresProcessingJobPort(sessions)
