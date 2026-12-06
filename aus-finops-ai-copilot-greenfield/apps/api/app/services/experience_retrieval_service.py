"""Governed same-tenant retrieval of deidentified historical experience.

Milvus is deliberately treated as an untrusted, rebuildable candidate source. This service validates
every candidate against PostgreSQL before exposing only sanitized authoritative text to an Agent.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.experience_operations import (
    ExperienceRescanJob,
)
from apps.api.app.models.experience_privacy import ExperiencePrivacyAssessment
from apps.api.app.models.historical_experience import (
    ExperienceApproval,
    ExperienceChunk,
    ExperienceIndexItem,
    ExperienceVersion,
    ExperienceVersionLifecycleState,
    HistoricalCaseExperience,
)
from apps.api.app.models.retrieval_bundle import (
    RetrievalAttempt,
    RetrievalBundle,
    RetrievalCandidate,
    RetrievalCandidateValidation,
    RetrievalSelection,
)
from apps.api.app.models.search_collection import (
    SearchCollectionFamilyState,
    SearchCollectionVersion,
)
from apps.api.app.repositories.retrieval_bundle_repository import RetrievalBundleRepository
from apps.api.app.services.experience_feature_gate import (
    ExperienceFeatureGate,
    ExperienceFeatureUnavailable,
)
from apps.api.app.services.experience_query_builder import (
    ExperienceQueryBuilder,
    ExperienceQueryBuildError,
)
from apps.api.app.services.experience_usage_service import ExperienceUsageService
from packages.retrieval.experience_retriever import ExperienceMilvusCandidate, ExperienceRetriever
from packages.retrieval.experience_selector import (
    ExperienceSelectionCandidate,
    select_representative_experiences,
)
from packages.schemas.agent_types import AgentName, TrustedRunContext
from packages.schemas.experience import (
    ExperienceAgentPurpose,
    ExperienceLifecycleStatus,
    ExperienceSearchRequest,
    ExperienceSearchResult,
    ExperienceSearchResultItem,
)
from packages.schemas.retrieval_types import RetrievalDomain, RetrievalPurpose
from packages.schemas.search_index_types import SearchCollectionFamily


class ExperienceRetrievalUnavailable(RuntimeError):
    """The optional experience domain is unavailable without widening scope or fallback."""


class ExperienceRetrievalService:
    # 1. 输入：调用方传入的 self、session、retriever、query_builder、maximum_results。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceRetrievalService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(
        self,
        session: AsyncSession,
        *,
        retriever: ExperienceRetriever,
        query_builder: ExperienceQueryBuilder,
        maximum_results: int = 3,
    ) -> None:
        if maximum_results < 1:
            raise ValueError("maximum_results must be positive")
        self._session = session
        self._retriever = retriever
        self._query_builder = query_builder
        self._maximum_results = maximum_results
        self._bundles = RetrievalBundleRepository(session)

    # 1. 输入：调用方传入的 self、trusted_context、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceRetrievalService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceSearchResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def search(
        self, *, trusted_context: TrustedRunContext, request: ExperienceSearchRequest
    ) -> ExperienceSearchResult:
        purpose = _purpose_for_context(trusted_context, request)
        try:
            self._query_builder.verify(trusted_context=trusted_context, request=request)
        except ExperienceQueryBuildError as error:
            raise ExperienceRetrievalUnavailable("experience_request_fingerprint_invalid") from error
        fingerprint = request.fingerprint
        if fingerprint is None:
            raise ExperienceRetrievalUnavailable("experience_request_fingerprint_required")
        async with self._transaction():
            collection = await self._active_collection()
            await self._require_feature_configuration(
                tenant_id=trusted_context.tenant_id,
                retrieval_config_version=collection.retrieval_config_version,
            )
            bundle = await self._bundles.create(
                RetrievalBundle(
                    tenant_id=trusted_context.tenant_id,
                    case_id=trusted_context.case_id,
                    run_id=trusted_context.run_id,
                    turn_id=trusted_context.turn_id,
                    purpose=RetrievalPurpose.TENANT_EXPERIENCE.value,
                    input_fingerprint=fingerprint.digest,
                    fingerprint_key_version=fingerprint.key_version,
                    request_signature=_request_signature(request),
                    authorization_policy_version=trusted_context.runtime_configuration.bundle_hash,
                    logical_collections={"tenant_experience": "tenant_experience_chunks"},
                    physical_collections={"tenant_experience": collection.physical_collection},
                    health_snapshot={"collection_health": collection.health_status},
                    embedding_config_version=collection.embedding_config_version,
                    retrieval_config_version=collection.retrieval_config_version,
                )
            )
            attempt = await self._bundles.append_attempt(
                RetrievalAttempt(
                    bundle_id=bundle.bundle_id,
                    attempt_number=1,
                    kind="original",
                    query_fingerprint=fingerprint.digest,
                    fingerprint_key_version=fingerprint.key_version,
                    canonicalization_version=fingerprint.canonicalization_version,
                    route_provenance={"domain": "tenant_experience", "source": "controlled_projection"},
                    timing_metadata={},
                )
            )
            candidates = await self._retriever.search(
                tenant_id=trusted_context.tenant_id,
                canonical_query=_canonical_query(request),
                physical_collection=collection.physical_collection,
                embedding_config_version=collection.embedding_config_version,
                retrieval_config_version=collection.retrieval_config_version,
            )
            accepted: list[ExperienceSelectionCandidate] = []
            for candidate in candidates:
                candidate_row = await self._bundles.append_candidate(
                    RetrievalCandidate(
                        attempt_id=attempt.attempt_id,
                        entity_id=candidate.entity_id,
                        chunk_id=candidate.chunk_id,
                        parent_chunk_id=candidate.parent_chunk_id,
                        source_id=candidate.experience_id,
                        source_version_id=candidate.version_id,
                        content_hash=candidate.content_hash,
                        domain=RetrievalDomain.TENANT_EXPERIENCE.value,
                        fused_rank=candidate.rank,
                        score_observations={"fused": "not_persisted_for_experience"},
                        physical_collection=candidate.physical_collection,
                        embedding_config_version=candidate.embedding_config_version,
                        retrieval_config_version=candidate.retrieval_config_version,
                    )
                )
                validated = await self._validate_candidate(
                    tenant_id=trusted_context.tenant_id,
                    candidate=candidate,
                    collection=collection,
                )
                await self._bundles.append_validation(
                    RetrievalCandidateValidation(
                        candidate_id=candidate_row.candidate_id,
                        accepted=validated is not None,
                        drop_reason=None if validated is not None else "not_searchable",
                        authoritative_source_version_id=(validated.version_id if validated else None),
                        authoritative_content_hash=(validated.content_hash if validated else None),
                        validation_version=1,
                    )
                )
                if validated is not None:
                    accepted.append(validated)
            selected = select_representative_experiences(accepted, maximum=self._maximum_results)
            result_items: list[ExperienceSearchResultItem] = []
            for order, item in enumerate(selected, start=1):
                candidate_id = await self._candidate_id_for_version(
                    bundle_id=bundle.bundle_id, version_id=item.version_id
                )
                if candidate_id is None:
                    raise ExperienceRetrievalUnavailable("selected_experience_candidate_missing")
                await self._bundles.append_selection(
                    RetrievalSelection(
                        bundle_id=bundle.bundle_id,
                        candidate_id=candidate_id,
                        child_chunk_id=await self._chunk_id_for_version(bundle.bundle_id, item.version_id),
                        parent_chunk_id=await self._parent_chunk_id_for_version(bundle.bundle_id, item.version_id),
                        neighbor_chunk_ids=[],
                        source_id=await self._experience_id_for_version(bundle.bundle_id, item.version_id),
                        source_version_id=item.version_id,
                        content_hash=item.content_hash,
                        rerank_observation={"selection": "diverse_representative"},
                        coverage_role="non_authoritative_internal_experience",
                        selection_order=order,
                        token_estimate=0,
                        citation_ref=f"internal-experience:{item.version_id}",
                    )
                )
                result_items.append(
                    ExperienceSearchResultItem(
                        version_id=item.version_id,
                        rank=item.rank,
                        relevance_band="applicable",
                        similarity_summary="controlled_hybrid_match",
                        material_difference_summary=item.material_difference,
                        outcome_category=item.outcome_category,
                        historical_policy_context=item.policy_context,
                        applicability_limits=item.applicability_limits,
                        sanitized_text=item.sanitized_text,
                        content_hash=item.content_hash,
                    )
                )
            finalized = await self._bundles.finalize(
                tenant_id=trusted_context.tenant_id,
                case_id=trusted_context.case_id,
                run_id=trusted_context.run_id,
                bundle_id=bundle.bundle_id,
                now=datetime.now().astimezone(),
            )
            usage_id = await ExperienceUsageService(self._session).record_returned(
                trusted_context=trusted_context,
                retrieval_bundle_id=finalized.bundle_id,
                request_fingerprint=fingerprint.digest,
                request_signature={"purpose": purpose.value, "config": collection.retrieval_config_version},
                items=tuple(result_items),
                degraded=False,
            )
            return ExperienceSearchResult(
                retrieval_bundle_id=finalized.bundle_id,
                usage_id=usage_id,
                result_items=tuple(result_items),
                no_applicable_experience=not result_items,
                degraded=False,
                reason_codes=("no_applicable_experience",) if not result_items else (),
            )

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceRetrievalService 所属的业务约束。
    # 3. 输出：返回签名约定的 SearchCollectionVersion；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _active_collection(self) -> SearchCollectionVersion:
        family = await self._session.scalar(
            select(SearchCollectionFamilyState).where(
                SearchCollectionFamilyState.family == SearchCollectionFamily.TENANT_EXPERIENCE_CHUNKS.value
            )
        )
        if family is None or family.current_collection_version_id is None:
            raise ExperienceRetrievalUnavailable("experience_collection_not_active")
        collection = await self._session.scalar(
            select(SearchCollectionVersion).where(
                SearchCollectionVersion.collection_version_id == family.current_collection_version_id,
                SearchCollectionVersion.build_status == "ready",
                SearchCollectionVersion.reconciliation_status == "complete",
                SearchCollectionVersion.health_status == "healthy",
            )
        )
        if collection is None or family.current_physical_collection != collection.physical_collection:
            raise ExperienceRetrievalUnavailable("experience_collection_not_healthy")
        return collection

    # 1. 输入：调用方传入的 self、tenant_id、retrieval_config_version。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 ExperienceRetrievalService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _require_feature_configuration(
        self, *, tenant_id: UUID, retrieval_config_version: str
    ) -> None:
        try:
            await ExperienceFeatureGate(self._session).require_retrieval_enabled(
                tenant_id=tenant_id, retrieval_config_version=retrieval_config_version
            )
        except ExperienceFeatureUnavailable as error:
            raise ExperienceRetrievalUnavailable(str(error)) from error

    # 1. 输入：调用方传入的 self、tenant_id、candidate、collection。
    # 2. 逻辑：验证输入和业务约束，并遵守 ExperienceRetrievalService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceSelectionCandidate | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _validate_candidate(
        self, *, tenant_id: UUID, candidate: ExperienceMilvusCandidate, collection: SearchCollectionVersion
    ) -> ExperienceSelectionCandidate | None:
        if (
            candidate.tenant_id != tenant_id
            or candidate.physical_collection != collection.physical_collection
            or candidate.embedding_config_version != collection.embedding_config_version
            or candidate.retrieval_config_version != collection.retrieval_config_version
        ):
            return None
        row = await self._session.execute(
            select(
                ExperienceIndexItem,
                ExperienceChunk,
                ExperienceVersion,
                ExperienceVersionLifecycleState,
                HistoricalCaseExperience,
                ExperiencePrivacyAssessment,
            )
            .join(ExperienceChunk, ExperienceChunk.chunk_id == ExperienceIndexItem.chunk_id)
            .join(ExperienceVersion, ExperienceVersion.version_id == ExperienceIndexItem.version_id)
            .join(ExperienceVersionLifecycleState, ExperienceVersionLifecycleState.version_id == ExperienceVersion.version_id)
            .join(HistoricalCaseExperience, HistoricalCaseExperience.experience_id == ExperienceVersion.experience_id)
            .join(ExperiencePrivacyAssessment, ExperiencePrivacyAssessment.assessment_id == ExperienceVersionLifecycleState.privacy_assessment_id)
            .where(
                ExperienceIndexItem.tenant_id == tenant_id,
                ExperienceIndexItem.entity_id == candidate.entity_id,
                ExperienceIndexItem.chunk_id == candidate.chunk_id,
                ExperienceIndexItem.version_id == candidate.version_id,
                ExperienceIndexItem.content_hash == candidate.content_hash,
            )
        )
        loaded = row.one_or_none()
        if loaded is None:
            return None
        index, chunk, version, state, experience, assessment = loaded
        if (
            chunk.chunk_kind != "child"
            or chunk.parent_chunk_id != candidate.parent_chunk_id
            or chunk.sanitized_text == ""
            or chunk.content_hash != candidate.content_hash
            or index.physical_collection != collection.physical_collection
            or index.processing_config_version
            != f"{collection.embedding_config_version}:{collection.retrieval_config_version}"
            or version.experience_id != candidate.experience_id
            or version.content_hash == ""
            or state.lifecycle_status != ExperienceLifecycleStatus.PUBLISHED.value
            or experience.lifecycle_status != ExperienceLifecycleStatus.PUBLISHED.value
            or experience.current_version_id != version.version_id
            or assessment.publishable is not True
            or assessment.risk_level in {"high", "critical"}
            or state.privacy_approval_id is None
            or state.knowledge_approval_id is None
        ):
            return None
        approvals = tuple(
            (
                await self._session.scalars(
                    select(ExperienceApproval)
                    .where(
                        ExperienceApproval.tenant_id == tenant_id,
                        ExperienceApproval.version_id == version.version_id,
                        ExperienceApproval.content_hash == version.content_hash,
                        ExperienceApproval.decision == "approve",
                        ExperienceApproval.approval_id.in_(
                            (state.privacy_approval_id, state.knowledge_approval_id)
                        ),
                    )
                )
            ).all()
        )
        if (
            len(approvals) != 2
            or {approval.stage for approval in approvals} != {"privacy", "knowledge"}
            or len({approval.actor_id for approval in approvals}) != 2
        ):
            return None
        blocking_rescan = await self._session.scalar(
            select(ExperienceRescanJob.rescan_job_id).where(
                ExperienceRescanJob.tenant_id == tenant_id,
                ExperienceRescanJob.version_id == version.version_id,
                (
                    ExperienceRescanJob.status.in_(("failed", "overdue"))
                    | (
                        ExperienceRescanJob.status.in_(("pending", "running"))
                        & (ExperienceRescanJob.available_at <= datetime.now().astimezone())
                    )
                ),
            )
        )
        if blocking_rescan is not None:
            return None
        content = version.structured_content
        return ExperienceSelectionCandidate(
            version_id=version.version_id,
            rank=candidate.rank,
            outcome_category=_content_text(content, "outcome_category", "unspecified"),
            material_difference=_content_text(content, "material_difference_summary", "generalized_pattern"),
            policy_context=_content_tuple(content, "historical_policy_labels"),
            applicability_limits=_content_tuple(content, "applicability_limits"),
            sanitized_text=chunk.sanitized_text,
            content_hash=chunk.content_hash,
        )

    # 1. 输入：调用方传入的 self、bundle_id、version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceRetrievalService 所属的业务约束。
    # 3. 输出：返回签名约定的 UUID | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _candidate_id_for_version(self, bundle_id: UUID, version_id: UUID) -> UUID | None:
        return cast(UUID | None, await self._session.scalar(
            select(RetrievalCandidate.candidate_id)
            .join(RetrievalAttempt, RetrievalAttempt.attempt_id == RetrievalCandidate.attempt_id)
            .where(RetrievalAttempt.bundle_id == bundle_id, RetrievalCandidate.source_version_id == version_id)
            .order_by(RetrievalCandidate.fused_rank)
        ))

    # 1. 输入：调用方传入的 self、bundle_id、version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceRetrievalService 所属的业务约束。
    # 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _chunk_id_for_version(self, bundle_id: UUID, version_id: UUID) -> UUID:
        value = await self._session.scalar(
            select(RetrievalCandidate.chunk_id)
            .join(RetrievalAttempt, RetrievalAttempt.attempt_id == RetrievalCandidate.attempt_id)
            .where(RetrievalAttempt.bundle_id == bundle_id, RetrievalCandidate.source_version_id == version_id)
            .order_by(RetrievalCandidate.fused_rank)
        )
        if value is None:
            raise ExperienceRetrievalUnavailable("selected_experience_chunk_missing")
        return value

    # 1. 输入：调用方传入的 self、bundle_id、version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceRetrievalService 所属的业务约束。
    # 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _parent_chunk_id_for_version(self, bundle_id: UUID, version_id: UUID) -> UUID:
        value = await self._session.scalar(
            select(RetrievalCandidate.parent_chunk_id)
            .join(RetrievalAttempt, RetrievalAttempt.attempt_id == RetrievalCandidate.attempt_id)
            .where(RetrievalAttempt.bundle_id == bundle_id, RetrievalCandidate.source_version_id == version_id)
            .order_by(RetrievalCandidate.fused_rank)
        )
        if value is None:
            raise ExperienceRetrievalUnavailable("selected_experience_parent_chunk_missing")
        return value

    # 1. 输入：调用方传入的 self、bundle_id、version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceRetrievalService 所属的业务约束。
    # 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _experience_id_for_version(self, bundle_id: UUID, version_id: UUID) -> UUID:
        value = await self._session.scalar(
            select(RetrievalCandidate.source_id)
            .join(RetrievalAttempt, RetrievalAttempt.attempt_id == RetrievalCandidate.attempt_id)
            .where(RetrievalAttempt.bundle_id == bundle_id, RetrievalCandidate.source_version_id == version_id)
            .order_by(RetrievalCandidate.fused_rank)
        )
        if value is None:
            raise ExperienceRetrievalUnavailable("selected_experience_source_missing")
        return value

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceRetrievalService 所属的业务约束。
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


# 1. 输入：调用方传入的 context、request。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ExperienceAgentPurpose；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _purpose_for_context(
    context: TrustedRunContext, request: ExperienceSearchRequest
) -> ExperienceAgentPurpose:
    expected = {
        AgentName.CASE_QA: ExperienceAgentPurpose.CASE_QA,
        AgentName.DRAFT: ExperienceAgentPurpose.DRAFT,
    }.get(context.agent)
    if expected is None or request.task_purpose is not expected:
        raise ExperienceRetrievalUnavailable("experience_search_agent_not_authorized")
    return expected


# 1. 输入：调用方传入的 request。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _canonical_query(request: ExperienceSearchRequest) -> str:
    """In-memory controlled query only; it is never persisted in a Bundle or usage receipt."""
    fields = (
        ("product", (request.product_category,)),
        ("issue", request.issue_types),
        ("fact", request.generalized_fact_codes),
        ("amount", request.generalized_amount_bands),
        ("time", request.relative_time_codes),
    )
    return " ".join(f"{name}:{','.join(sorted(values))}" for name, values in fields if values)


# 1. 输入：调用方传入的 request。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _request_signature(request: ExperienceSearchRequest) -> str:
    return "experience:" + request.task_purpose.value


# 1. 输入：调用方传入的 content、key、fallback。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _content_text(content: dict[str, object], key: str, fallback: str) -> str:
    value = content.get(key)
    return value if isinstance(value, str) and value else fallback


# 1. 输入：调用方传入的 content、key。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _content_tuple(content: dict[str, object], key: str) -> tuple[str, ...]:
    value = content.get(key)
    if not isinstance(value, list | tuple):
        return ()
    return tuple(item for item in value if isinstance(item, str) and item)
