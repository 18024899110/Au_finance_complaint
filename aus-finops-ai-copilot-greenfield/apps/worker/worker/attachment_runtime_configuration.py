"""Approved configuration loader for the isolated attachment-processing Worker."""
from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, PositiveInt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.search_collection import (
    SearchCollectionFamilyState,
    SearchCollectionVersion,
)
from apps.api.app.models.security import ActiveConfiguration, ConfigurationVersion
from apps.api.app.schemas.runtime_configuration import (
    RuntimeReliabilityConfig,
    validate_runtime_reliability,
)
from packages.ingestion.chunk_config import ChunkingConfig
from packages.ingestion.untrusted_content import UntrustedContentConfig
from packages.schemas.search_index_types import SearchCollectionFamily

ATTACHMENT_PROCESSING_CONFIGURATION_KEY = "attachment.processing.v1"
RUNTIME_RELIABILITY_CONFIGURATION_KEY = "runtime.reliability"


class AttachmentProcessingConfigurationUnavailable(RuntimeError):
    """No approved, mutually consistent attachment-processing configuration is active."""


class AttachmentProcessingConfiguration(BaseModel):
    """Evaluated values only; infrastructure endpoints remain deployment-owned."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    preprocessing_config_version: str = Field(min_length=1, max_length=128)
    chunking: ChunkingConfig
    untrusted_content: UntrustedContentConfig
    embedding_config_version: str = Field(min_length=1, max_length=128)
    retrieval_config_version: str = Field(min_length=1, max_length=128)
    clamav_timeout_seconds: float = Field(gt=0)
    sanitizer_timeout_seconds: float = Field(gt=0)
    ocr_timeout_seconds: float = Field(gt=0)
    worker_concurrency: PositiveInt
    measured_dispatch_send_timeout_milliseconds: PositiveInt
    document_ocr_gold_set_ref: str = Field(min_length=1, max_length=512)
    document_ocr_report_ref: str = Field(min_length=1, max_length=512)
    file_safety_report_ref: str = Field(min_length=1, max_length=512)


@dataclass(frozen=True, slots=True)
class ApprovedAttachmentProcessingConfiguration:
    configuration_version_id: str
    configuration_version: int
    parameters: AttachmentProcessingConfiguration
    runtime_reliability: RuntimeReliabilityConfig
    physical_collection: str


# 1. 输入：调用方传入的 session。
# 2. 逻辑：加载持久化或外部数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ApprovedAttachmentProcessingConfiguration；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
async def load_approved_attachment_processing_configuration(
    session: AsyncSession,
) -> ApprovedAttachmentProcessingConfiguration:
    """Load only active global records and reject Alias/configuration drift before work starts."""
    processing = await _active_configuration(session, ATTACHMENT_PROCESSING_CONFIGURATION_KEY)
    reliability = await _active_configuration(session, RUNTIME_RELIABILITY_CONFIGURATION_KEY)
    try:
        parameters = AttachmentProcessingConfiguration.model_validate(processing.payload)
        runtime_reliability = validate_runtime_reliability(
            reliability.payload,
            measured_dispatch_send_timeout_milliseconds=(
                parameters.measured_dispatch_send_timeout_milliseconds
            ),
        )
    except (TypeError, ValueError) as error:
        raise AttachmentProcessingConfigurationUnavailable(
            "attachment_processing_configuration_invalid"
        ) from error

    collection = await _active_attachment_collection(session)
    if (
        collection.embedding_config_version != parameters.embedding_config_version
        or collection.retrieval_config_version != parameters.retrieval_config_version
    ):
        raise AttachmentProcessingConfigurationUnavailable("attachment_collection_configuration_drift")
    return ApprovedAttachmentProcessingConfiguration(
        configuration_version_id=str(processing.configuration_version_id),
        configuration_version=processing.version,
        parameters=parameters,
        runtime_reliability=runtime_reliability,
        physical_collection=collection.physical_collection,
    )


# 1. 输入：调用方传入的 session、key。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ConfigurationVersion；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
async def _active_configuration(session: AsyncSession, key: str) -> ConfigurationVersion:
    record = await session.scalar(
        select(ConfigurationVersion)
        .join(
            ActiveConfiguration,
            ActiveConfiguration.configuration_version_id == ConfigurationVersion.configuration_version_id,
        )
        .where(
            ActiveConfiguration.tenant_id.is_(None),
            ActiveConfiguration.key == key,
            ConfigurationVersion.tenant_id.is_(None),
            ConfigurationVersion.key == key,
            ConfigurationVersion.status == "active",
        )
    )
    if record is None:
        raise AttachmentProcessingConfigurationUnavailable(f"active_configuration_missing:{key}")
    return record


# 1. 输入：调用方传入的 session。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 SearchCollectionVersion；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
async def _active_attachment_collection(session: AsyncSession) -> SearchCollectionVersion:
    family = SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value
    state = await session.get(SearchCollectionFamilyState, family)
    if state is None or state.current_collection_version_id is None:
        raise AttachmentProcessingConfigurationUnavailable("attachment_collection_alias_unavailable")
    collection = await session.scalar(
        select(SearchCollectionVersion).where(
            SearchCollectionVersion.collection_version_id == state.current_collection_version_id,
            SearchCollectionVersion.family == family,
            SearchCollectionVersion.physical_collection == state.current_physical_collection,
            SearchCollectionVersion.build_status == "ready",
            SearchCollectionVersion.reconciliation_status == "complete",
            SearchCollectionVersion.health_status == "healthy",
            SearchCollectionVersion.gold_set_report_ref.is_not(None),
            SearchCollectionVersion.security_report_ref.is_not(None),
            SearchCollectionVersion.capacity_report_ref.is_not(None),
        )
    )
    if collection is None:
        raise AttachmentProcessingConfigurationUnavailable("attachment_collection_not_approved_healthy")
    return collection
