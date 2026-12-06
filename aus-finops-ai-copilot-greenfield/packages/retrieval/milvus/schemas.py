"""Explicit schema specifications for versioned attachment Collections."""
from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator


class AttachmentCollectionConfig(BaseModel):
    """Evaluated schema settings with deliberately no production defaults."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    physical_collection: str = Field(pattern=r"^case_attachment_chunks_[a-z0-9_]+$")
    dense_vector_dimension: PositiveInt
    hnsw_m: PositiveInt
    hnsw_ef_construction: PositiveInt
    dense_metric_type: str = Field(min_length=1, max_length=32)
    bm25_analyzer_config_version: str = Field(min_length=1, max_length=128)
    chunk_config_version: str = Field(min_length=1, max_length=128)
    projection_config_version: str = Field(min_length=1, max_length=128)
    embedding_config_version: str = Field(min_length=1, max_length=128)
    retrieval_config_version: str = Field(min_length=1, max_length=128)


@dataclass(frozen=True, slots=True)
class MilvusFieldSpec:
    name: str
    data_type: str
    nullable: bool = False
    primary_key: bool = False
    partition_key: bool = False
    dimension: int | None = None
    max_length: int | None = None


@dataclass(frozen=True, slots=True)
class MilvusCollectionSchema:
    collection_name: str
    enable_dynamic_field: bool
    partition_key_field: str | None
    fields: tuple[MilvusFieldSpec, ...]
    dense_hnsw: dict[str, int | str]
    bm25_analyzer_config_version: str


# 1. 输入：调用方传入的 config。
# 2. 逻辑：组装上下文、请求或领域对象，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 MilvusCollectionSchema；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def build_attachment_schema(*, config: AttachmentCollectionConfig) -> MilvusCollectionSchema:
    return MilvusCollectionSchema(
        collection_name=config.physical_collection,
        enable_dynamic_field=False,
        partition_key_field="tenant_id",
        fields=(
            MilvusFieldSpec("entity_id", "VARCHAR", primary_key=True),
            MilvusFieldSpec("tenant_id", "VARCHAR", partition_key=True),
            MilvusFieldSpec("case_id", "VARCHAR"),
            MilvusFieldSpec("attachment_id", "VARCHAR"),
            MilvusFieldSpec("source_version_id", "VARCHAR"),
            MilvusFieldSpec("child_chunk_id", "VARCHAR"),
            MilvusFieldSpec("parent_chunk_id", "VARCHAR"),
            MilvusFieldSpec("content_hash", "VARCHAR"),
            MilvusFieldSpec("canonical_version", "VARCHAR"),
            MilvusFieldSpec("chunk_config_version", "VARCHAR"),
            MilvusFieldSpec("projection_config_version", "VARCHAR"),
            MilvusFieldSpec("embedding_config_version", "VARCHAR"),
            MilvusFieldSpec("retrieval_config_version", "VARCHAR"),
            MilvusFieldSpec("index_visibility", "VARCHAR"),
            MilvusFieldSpec("page_start", "INT64"),
            MilvusFieldSpec("page_end", "INT64"),
            MilvusFieldSpec("search_text", "VARCHAR"),
            MilvusFieldSpec(
                "dense_vector", "FLOAT_VECTOR", dimension=config.dense_vector_dimension
            ),
            MilvusFieldSpec("bm25_sparse_vector", "SPARSE_FLOAT_VECTOR"),
        ),
        dense_hnsw={
            "metric_type": config.dense_metric_type,
            "M": config.hnsw_m,
            "efConstruction": config.hnsw_ef_construction,
        },
        bm25_analyzer_config_version=config.bm25_analyzer_config_version,
    )


class _PolicyCollectionConfig(BaseModel):
    """Explicit, evaluated settings for one versioned policy Collection."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    physical_collection: str
    dense_vector_dimension: PositiveInt
    hnsw_m: PositiveInt
    hnsw_ef_construction: PositiveInt
    dense_metric_type: str = Field(min_length=1, max_length=32)
    bm25_analyzer_config_version: str = Field(min_length=1, max_length=128)
    chunk_config_version: str = Field(min_length=1, max_length=128)
    projection_config_version: str = Field(min_length=1, max_length=128)
    embedding_config_version: str = Field(min_length=1, max_length=128)
    retrieval_config_version: str = Field(min_length=1, max_length=128)
    varchar_max_lengths: dict[str, PositiveInt]

    required_varchar_fields: ClassVar[frozenset[str]] = frozenset()

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 _PolicyCollectionConfig 所属的业务约束。
    # 3. 输出：返回签名约定的 _PolicyCollectionConfig；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @model_validator(mode="after")
    def has_exact_varchar_lengths(self) -> _PolicyCollectionConfig:
        actual_fields = frozenset(self.varchar_max_lengths)
        if actual_fields != self.required_varchar_fields:
            raise ValueError(
                "VARCHAR lengths must be provided exactly for the configured Collection fields"
            )
        return self


class TenantPolicyCollectionConfig(_PolicyCollectionConfig):
    physical_collection: str = Field(pattern=r"^tenant_policy_chunks_[a-z0-9_]+$")

    required_varchar_fields: ClassVar[frozenset[str]] = frozenset(
        {
            "entity_id",
            "tenant_id",
            "policy_id",
            "product_area",
            "jurisdiction",
            "source_id",
            "source_version_id",
            "child_chunk_id",
            "parent_chunk_id",
            "content_hash",
            "chunk_config_version",
            "projection_config_version",
            "embedding_config_version",
            "retrieval_config_version",
            "approval_status",
            "activation_status",
            "index_visibility",
            "search_text",
        }
    )


class OfficialPolicyCollectionConfig(_PolicyCollectionConfig):
    physical_collection: str = Field(pattern=r"^official_policy_chunks_[a-z0-9_]+$")

    required_varchar_fields: ClassVar[frozenset[str]] = frozenset(
        {
            "entity_id",
            "official_policy_id",
            "authority",
            "jurisdiction",
            "source_id",
            "source_version_id",
            "child_chunk_id",
            "parent_chunk_id",
            "content_hash",
            "chunk_config_version",
            "projection_config_version",
            "embedding_config_version",
            "retrieval_config_version",
            "approval_status",
            "activation_status",
            "index_visibility",
            "search_text",
        }
    )


class TenantExperienceCollectionConfig(_PolicyCollectionConfig):
    """Explicit schema settings for the tenant-deidentified experience Alias family."""

    physical_collection: str = Field(pattern=r"^tenant_experience_chunks_[a-z0-9_]+$")

    required_varchar_fields: ClassVar[frozenset[str]] = frozenset(
        {
            "entity_id",
            "tenant_id",
            "authoritative_chunk_id",
            "parent_chunk_id",
            "experience_id",
            "experience_version_id",
            "content_hash",
            "chunk_config_version",
            "projection_config_version",
            "embedding_config_version",
            "retrieval_config_version",
            "privacy_assessment_id",
            "privacy_approval_id",
            "knowledge_approval_id",
            "publication_status",
            "search_text",
        }
    )


# 1. 输入：调用方传入的 config、name、nullable、primary_key、partition_key。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 MilvusFieldSpec；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _varchar_field(
    config: _PolicyCollectionConfig,
    name: str,
    *,
    nullable: bool = False,
    primary_key: bool = False,
    partition_key: bool = False,
) -> MilvusFieldSpec:
    return MilvusFieldSpec(
        name=name,
        data_type="VARCHAR",
        max_length=config.varchar_max_lengths[name],
        nullable=nullable,
        primary_key=primary_key,
        partition_key=partition_key,
    )


# 1. 输入：调用方传入的 config。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[MilvusFieldSpec, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _common_policy_fields(config: _PolicyCollectionConfig) -> tuple[MilvusFieldSpec, ...]:
    return (
        _varchar_field(config, "entity_id", primary_key=True),
        _varchar_field(config, "source_id"),
        _varchar_field(config, "source_version_id"),
        _varchar_field(config, "child_chunk_id"),
        _varchar_field(config, "parent_chunk_id"),
        _varchar_field(config, "content_hash"),
        _varchar_field(config, "chunk_config_version"),
        _varchar_field(config, "projection_config_version"),
        _varchar_field(config, "embedding_config_version"),
        _varchar_field(config, "retrieval_config_version"),
        _varchar_field(config, "approval_status"),
        _varchar_field(config, "activation_status"),
        _varchar_field(config, "index_visibility"),
        MilvusFieldSpec("effective_from", "INT64"),
        MilvusFieldSpec("effective_to", "INT64", nullable=True),
        MilvusFieldSpec("indexed_at", "INT64"),
        MilvusFieldSpec("page_start", "INT64"),
        MilvusFieldSpec("page_end", "INT64"),
        _varchar_field(config, "search_text"),
        MilvusFieldSpec(
            "dense_vector", "FLOAT_VECTOR", dimension=config.dense_vector_dimension
        ),
        MilvusFieldSpec("bm25_sparse_vector", "SPARSE_FLOAT_VECTOR"),
    )


# 1. 输入：调用方传入的 config、partition_key_field、family_fields。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 MilvusCollectionSchema；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _policy_schema(
    *,
    config: _PolicyCollectionConfig,
    partition_key_field: str | None,
    family_fields: tuple[MilvusFieldSpec, ...],
) -> MilvusCollectionSchema:
    return MilvusCollectionSchema(
        collection_name=config.physical_collection,
        enable_dynamic_field=False,
        partition_key_field=partition_key_field,
        fields=family_fields + _common_policy_fields(config),
        dense_hnsw={
            "metric_type": config.dense_metric_type,
            "M": config.hnsw_m,
            "efConstruction": config.hnsw_ef_construction,
        },
        bm25_analyzer_config_version=config.bm25_analyzer_config_version,
    )


# 1. 输入：调用方传入的 config。
# 2. 逻辑：组装上下文、请求或领域对象，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 MilvusCollectionSchema；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def build_tenant_policy_schema(
    *, config: TenantPolicyCollectionConfig
) -> MilvusCollectionSchema:
    """Build the restricted search projection schema for a tenant policy family."""

    return _policy_schema(
        config=config,
        partition_key_field="tenant_id",
        family_fields=(
            _varchar_field(config, "tenant_id", partition_key=True),
            _varchar_field(config, "policy_id"),
            _varchar_field(config, "product_area"),
            _varchar_field(config, "jurisdiction"),
        ),
    )


# 1. 输入：调用方传入的 config。
# 2. 逻辑：组装上下文、请求或领域对象，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 MilvusCollectionSchema；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def build_official_policy_schema(
    *, config: OfficialPolicyCollectionConfig
) -> MilvusCollectionSchema:
    """Build the global official-policy search projection schema without tenant or Case scope."""

    return _policy_schema(
        config=config,
        partition_key_field=None,
        family_fields=(
            _varchar_field(config, "official_policy_id"),
            _varchar_field(config, "authority"),
            _varchar_field(config, "jurisdiction"),
            MilvusFieldSpec("snapshot_version", "INT64"),
        ),
    )


# 1. 输入：调用方传入的 config。
# 2. 逻辑：组装上下文、请求或领域对象，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 MilvusCollectionSchema；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def build_tenant_experience_schema(
    *, config: TenantExperienceCollectionConfig
) -> MilvusCollectionSchema:
    """Build the explicit, non-dynamic, tenant-partitioned experience schema."""

    return MilvusCollectionSchema(
        collection_name=config.physical_collection,
        enable_dynamic_field=False,
        partition_key_field="tenant_id",
        fields=(
            _varchar_field(config, "entity_id", primary_key=True),
            _varchar_field(config, "tenant_id", partition_key=True),
            _varchar_field(config, "authoritative_chunk_id"),
            _varchar_field(config, "parent_chunk_id"),
            _varchar_field(config, "experience_id"),
            _varchar_field(config, "experience_version_id"),
            _varchar_field(config, "content_hash"),
            _varchar_field(config, "chunk_config_version"),
            _varchar_field(config, "projection_config_version"),
            _varchar_field(config, "embedding_config_version"),
            _varchar_field(config, "retrieval_config_version"),
            _varchar_field(config, "privacy_assessment_id"),
            _varchar_field(config, "privacy_approval_id"),
            _varchar_field(config, "knowledge_approval_id"),
            _varchar_field(config, "publication_status"),
            _varchar_field(config, "search_text"),
            MilvusFieldSpec("dense_vector", "FLOAT_VECTOR", dimension=config.dense_vector_dimension),
            MilvusFieldSpec("bm25_sparse_vector", "SPARSE_FLOAT_VECTOR"),
        ),
        dense_hnsw={
            "metric_type": config.dense_metric_type,
            "M": config.hnsw_m,
            "efConstruction": config.hnsw_ef_construction,
        },
        bm25_analyzer_config_version=config.bm25_analyzer_config_version,
    )
