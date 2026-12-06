"""Load approved, versioned configuration for the attachment Milvus Worker domain."""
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
from packages.schemas.search_index_types import SearchCollectionFamily

MILVUS_WORKER_CONFIGURATION_KEY = "milvus.worker.v1"
RUNTIME_RELIABILITY_CONFIGURATION_KEY = "runtime.reliability"


class MilvusWorkerConfigurationUnavailable(RuntimeError):
    """The Worker must not consume jobs without approved matching configuration."""


class MilvusWorkerConfiguration(BaseModel):
    """Evaluated index values; endpoints and credentials remain deployment-owned."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    dense_vector_dimension: PositiveInt
    worker_concurrency: PositiveInt
    measured_dispatch_send_timeout_milliseconds: PositiveInt
    embedding_config_version: str = Field(min_length=1, max_length=128)
    retrieval_config_version: str = Field(min_length=1, max_length=128)
    embedding_evaluation_report_ref: str = Field(min_length=1, max_length=512)
    retrieval_gold_set_report_ref: str = Field(min_length=1, max_length=512)
    security_report_ref: str = Field(min_length=1, max_length=512)
    capacity_report_ref: str = Field(min_length=1, max_length=512)


@dataclass(frozen=True, slots=True)
class ApprovedMilvusWorkerConfiguration:
    configuration_version_id: str
    configuration_version: int
    parameters: MilvusWorkerConfiguration
    runtime_reliability: RuntimeReliabilityConfig
    physical_collection: str


# 1. 输入：调用方传入的 session。
# 2. 逻辑：加载持久化或外部数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ApprovedMilvusWorkerConfiguration；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
async def load_approved_milvus_worker_configuration(
    session: AsyncSession,
) -> ApprovedMilvusWorkerConfiguration:
    """Load only an active attachment Collection with the full required gate evidence."""
    worker = await _active_configuration(session, MILVUS_WORKER_CONFIGURATION_KEY)
    reliability = await _active_configuration(session, RUNTIME_RELIABILITY_CONFIGURATION_KEY)
    try:
        parameters = MilvusWorkerConfiguration.model_validate(worker.payload)
        runtime_reliability = validate_runtime_reliability(
            reliability.payload,
            measured_dispatch_send_timeout_milliseconds=(
                parameters.measured_dispatch_send_timeout_milliseconds
            ),
        )
    except (TypeError, ValueError) as error:
        raise MilvusWorkerConfigurationUnavailable("milvus_worker_configuration_invalid") from error
    collection = await _active_attachment_collection(session)
    if (
        collection.embedding_config_version != parameters.embedding_config_version
        or collection.retrieval_config_version != parameters.retrieval_config_version
        or collection.gold_set_report_ref != parameters.retrieval_gold_set_report_ref
        or collection.security_report_ref != parameters.security_report_ref
        or collection.capacity_report_ref != parameters.capacity_report_ref
    ):
        raise MilvusWorkerConfigurationUnavailable("milvus_worker_collection_configuration_drift")
    return ApprovedMilvusWorkerConfiguration(
        configuration_version_id=str(worker.configuration_version_id),
        configuration_version=worker.version,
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
        raise MilvusWorkerConfigurationUnavailable(f"active_configuration_missing:{key}")
    return record


# 1. 输入：调用方传入的 session。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 SearchCollectionVersion；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
async def _active_attachment_collection(session: AsyncSession) -> SearchCollectionVersion:
    family = SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS.value
    state = await session.get(SearchCollectionFamilyState, family)
    if state is None or state.current_collection_version_id is None:
        raise MilvusWorkerConfigurationUnavailable("attachment_collection_alias_unavailable")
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
        raise MilvusWorkerConfigurationUnavailable("attachment_collection_not_approved_healthy")
    return collection
