"""Process entry point for the isolated attachment-processing Celery Worker."""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.worker.worker.attachment_composition import (
    AttachmentProcessingCompositionConfig,
    AttachmentProcessingRuntime,
    configure_attachment_processing_worker,
)
from apps.worker.worker.attachment_runtime_configuration import (
    ApprovedAttachmentProcessingConfiguration,
    load_approved_attachment_processing_configuration,
)
from apps.worker.worker.celery_app import celery_app
from apps.worker.worker.services.attachment_processing_workspace import Boto3AttachmentObjectClient


@dataclass(frozen=True, slots=True)
class AttachmentProcessingInfrastructure:
    database_url: str
    worker_id: str
    object_bucket: str
    work_root: Path
    clamav_host: str
    clamav_port: int
    sanitizer_base_url: str
    ocr_base_url: str


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AttachmentProcessingInfrastructure；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def attachment_processing_infrastructure_from_environment() -> AttachmentProcessingInfrastructure:
    """Read endpoint and credential-adjacent deployment settings, never business parameters."""
    return AttachmentProcessingInfrastructure(
        database_url=_required("DATABASE_URL"),
        worker_id=_required("ATTACHMENT_PROCESSING_WORKER_ID"),
        object_bucket=_required("ATTACHMENT_PROCESSING_S3_BUCKET"),
        work_root=Path(_required("ATTACHMENT_PROCESSING_WORK_ROOT")),
        clamav_host=_required("ATTACHMENT_PROCESSING_CLAMAV_HOST"),
        clamav_port=_positive_int("ATTACHMENT_PROCESSING_CLAMAV_PORT"),
        sanitizer_base_url=_http_url("ATTACHMENT_PROCESSING_SANITIZER_BASE_URL"),
        ocr_base_url=_http_url("ATTACHMENT_PROCESSING_OCR_BASE_URL"),
    )


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AttachmentProcessingRuntime；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
async def configure_from_approved_database_configuration() -> AttachmentProcessingRuntime:
    infrastructure = attachment_processing_infrastructure_from_environment()
    engine = create_async_engine(infrastructure.database_url, pool_pre_ping=True)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with sessions() as session:
            approved = await load_approved_attachment_processing_configuration(session)
    finally:
        await engine.dispose()
    return configure_attachment_processing_worker(
        config=_composition_config(infrastructure=infrastructure, approved=approved),
        object_client=Boto3AttachmentObjectClient.from_environment(),
    )


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：运行一个受控的工作单元，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def run_attachment_processing_worker() -> int:
    """Configure once before Celery consumes durable job IDs from its dedicated queue."""
    runtime = asyncio.run(configure_from_approved_database_configuration())
    try:
        celery_app.worker_main(
            [
                "worker",
                "--loglevel=INFO",
                "--queues=attachment_processing",
                f"--concurrency={runtime.worker_concurrency}",
            ]
        )
    finally:
        asyncio.run(runtime.dispose())
    return 0


# 1. 输入：调用方传入的 infrastructure、approved。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AttachmentProcessingCompositionConfig；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _composition_config(
    *,
    infrastructure: AttachmentProcessingInfrastructure,
    approved: ApprovedAttachmentProcessingConfiguration,
) -> AttachmentProcessingCompositionConfig:
    parameters = approved.parameters
    return AttachmentProcessingCompositionConfig(
        database_url=infrastructure.database_url,
        worker_id=infrastructure.worker_id,
        object_bucket=infrastructure.object_bucket,
        work_root=infrastructure.work_root,
        clamav_host=infrastructure.clamav_host,
        clamav_port=infrastructure.clamav_port,
        clamav_timeout_seconds=parameters.clamav_timeout_seconds,
        sanitizer_base_url=infrastructure.sanitizer_base_url,
        sanitizer_timeout_seconds=parameters.sanitizer_timeout_seconds,
        ocr_base_url=infrastructure.ocr_base_url,
        ocr_timeout_seconds=parameters.ocr_timeout_seconds,
        preprocessing_config_version=parameters.preprocessing_config_version,
        chunking=parameters.chunking,
        untrusted_content=parameters.untrusted_content,
        physical_collection=approved.physical_collection,
        embedding_config_version=parameters.embedding_config_version,
        retrieval_config_version=parameters.retrieval_config_version,
        lease_seconds=approved.runtime_reliability.run_lease_seconds,
        heartbeat_seconds=approved.runtime_reliability.heartbeat_seconds,
        worker_concurrency=parameters.worker_concurrency,
    )


# 1. 输入：调用方传入的 name。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"{name} is required")
    return value


# 1. 输入：调用方传入的 name。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _positive_int(name: str) -> int:
    try:
        value = int(_required(name))
    except ValueError as error:
        raise ValueError(f"{name} must be a positive integer") from error
    if value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


# 1. 输入：调用方传入的 name。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _http_url(name: str) -> str:
    value = _required(name)
    if not value.startswith(("http://", "https://")):
        raise ValueError(f"{name} must be an explicit HTTP(S) URL")
    return value
