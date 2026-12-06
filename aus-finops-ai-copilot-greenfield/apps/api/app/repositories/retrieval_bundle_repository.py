"""Reference-only retrieval Bundle persistence and scoped hydration projections."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.retrieval_bundle import (
    RetrievalAttempt,
    RetrievalBundle,
    RetrievalCandidate,
    RetrievalCandidateValidation,
    RetrievalSelection,
)
from packages.schemas.retrieval_bundle_types import (
    BundleHydrationProjection,
    BundleHydrationSelection,
    QueryAttemptKind,
    RetrievalAttemptRef,
    RetrievalBundleRef,
)
from packages.schemas.retrieval_types import RetrievalDomain, RetrievalPurpose


class RetrievalBundleStateError(ValueError):
    """Raised when an append-only Bundle transition is invalid."""


class RetrievalBundleRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RetrievalBundleRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、bundle。
    # 2. 逻辑：创建新的领域记录，并遵守 RetrievalBundleRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 RetrievalBundle；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def create(self, bundle: RetrievalBundle) -> RetrievalBundle:
        if bundle.purpose == RetrievalPurpose.POLICY_ISSUE.value and bundle.policy_issue_id is None:
            raise RetrievalBundleStateError("a Policy Bundle requires its issue ID")
        if bundle.purpose != RetrievalPurpose.POLICY_ISSUE.value and bundle.policy_issue_id is not None:
            raise RetrievalBundleStateError("only a Policy Bundle may have a policy issue ID")
        _reject_forbidden_text(bundle.health_snapshot)
        self._session.add(bundle)
        await self._session.flush()
        return bundle

    # 1. 输入：调用方传入的 self、attempt。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RetrievalBundleRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 RetrievalAttempt；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def append_attempt(self, attempt: RetrievalAttempt) -> RetrievalAttempt:
        bundle = await self._mutable_bundle(attempt.bundle_id)
        attempts = tuple(
            (
                await self._session.scalars(
                    select(RetrievalAttempt)
                    .where(RetrievalAttempt.bundle_id == bundle.bundle_id)
                    .order_by(RetrievalAttempt.attempt_number)
                )
            ).all()
        )
        expected_number = len(attempts) + 1
        if attempt.attempt_number != expected_number or expected_number > 2:
            raise RetrievalBundleStateError("retrieval attempts must be appended in the two-attempt order")
        if expected_number == 1 and (
            attempt.parent_attempt_id is not None or attempt.rewrite_reason_code is not None
        ):
            raise RetrievalBundleStateError("the original attempt cannot have rewrite provenance")
        if expected_number == 2 and (
            attempt.parent_attempt_id != attempts[0].attempt_id or attempt.rewrite_reason_code is None
        ):
            raise RetrievalBundleStateError("the rewrite attempt must reference the original attempt")
        _reject_forbidden_text(attempt.route_provenance)
        _reject_forbidden_text(attempt.timing_metadata)
        self._session.add(attempt)
        await self._session.flush()
        return attempt

    # 1. 输入：调用方传入的 self、candidate。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RetrievalBundleRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 RetrievalCandidate；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def append_candidate(self, candidate: RetrievalCandidate) -> RetrievalCandidate:
        await self._mutable_bundle_for_attempt(candidate.attempt_id)
        _reject_forbidden_text(candidate.score_observations)
        self._session.add(candidate)
        await self._session.flush()
        return candidate

    # 1. 输入：调用方传入的 self、validation。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RetrievalBundleRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 RetrievalCandidateValidation；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def append_validation(
        self, validation: RetrievalCandidateValidation
    ) -> RetrievalCandidateValidation:
        await self._mutable_bundle_for_candidate(validation.candidate_id)
        self._session.add(validation)
        await self._session.flush()
        return validation

    # 1. 输入：调用方传入的 self、selection。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RetrievalBundleRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 RetrievalSelection；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def append_selection(self, selection: RetrievalSelection) -> RetrievalSelection:
        bundle = await self._mutable_bundle(selection.bundle_id)
        candidate_bundle_id: UUID | None = await self._session.scalar(
            select(RetrievalAttempt.bundle_id)
            .join(RetrievalCandidate, RetrievalCandidate.attempt_id == RetrievalAttempt.attempt_id)
            .where(RetrievalCandidate.candidate_id == selection.candidate_id)
        )
        if candidate_bundle_id != bundle.bundle_id:
            raise RetrievalBundleStateError("a Bundle may only select its own candidate")
        accepted = await self._session.scalar(
            select(RetrievalCandidateValidation.validation_id).where(
                RetrievalCandidateValidation.candidate_id == selection.candidate_id,
                RetrievalCandidateValidation.accepted.is_(True),
            )
        )
        if accepted is None:
            raise RetrievalBundleStateError("a selection requires an accepted candidate")
        _reject_forbidden_text(selection.rerank_observation)
        self._session.add(selection)
        await self._session.flush()
        return selection

    # 1. 输入：调用方传入的 self、tenant_id、case_id、run_id、bundle_id、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RetrievalBundleRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 RetrievalBundle；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def finalize(
        self, *, tenant_id: UUID, case_id: UUID, run_id: UUID, bundle_id: UUID, now: datetime
    ) -> RetrievalBundle:
        bundle = await self._mutable_bundle(
            bundle_id, tenant_id=tenant_id, case_id=case_id, run_id=run_id
        )
        attempts = tuple(
            (
                await self._session.scalars(
                    select(RetrievalAttempt)
                    .where(RetrievalAttempt.bundle_id == bundle.bundle_id)
                    .order_by(RetrievalAttempt.attempt_number)
                )
            ).all()
        )
        if not attempts:
            raise RetrievalBundleStateError("a Bundle needs at least one retrieval attempt")
        candidates = tuple(
            (
                await self._session.scalars(
                    select(RetrievalCandidate)
                    .join(RetrievalAttempt, RetrievalAttempt.attempt_id == RetrievalCandidate.attempt_id)
                    .where(RetrievalAttempt.bundle_id == bundle.bundle_id)
                    .order_by(RetrievalCandidate.candidate_id)
                )
            ).all()
        )
        candidate_ids = {candidate.candidate_id for candidate in candidates}
        validation_ids = tuple(
            (
                await self._session.scalars(
                    select(RetrievalCandidateValidation.candidate_id).where(
                        RetrievalCandidateValidation.candidate_id.in_(candidate_ids)
                    )
                )
            ).all()
            if candidate_ids
            else ()
        )
        if candidate_ids != set(validation_ids):
            raise RetrievalBundleStateError("every retrieved candidate requires a validation record")
        selections = tuple(
            (
                await self._session.scalars(
                    select(RetrievalSelection)
                    .where(RetrievalSelection.bundle_id == bundle.bundle_id)
                    .order_by(RetrievalSelection.selection_order)
                )
            ).all()
        )
        bundle.integrity_hash = _integrity_hash(bundle, attempts, candidates, selections)
        bundle.finalized = True
        bundle.finalized_at = now
        await self._session.flush()
        return bundle

    # 1. 输入：调用方传入的 self、tenant_id、case_id、run_id、bundle_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RetrievalBundleRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 BundleHydrationProjection | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def hydration_projection(
        self, *, tenant_id: UUID, case_id: UUID, run_id: UUID, bundle_id: UUID
    ) -> BundleHydrationProjection | None:
        bundle: RetrievalBundle | None = await self._session.scalar(
            select(RetrievalBundle).where(
                RetrievalBundle.bundle_id == bundle_id,
                RetrievalBundle.tenant_id == tenant_id,
                RetrievalBundle.case_id == case_id,
                RetrievalBundle.run_id == run_id,
                RetrievalBundle.finalized.is_(True),
            )
        )
        if bundle is None or bundle.integrity_hash is None:
            return None
        attempts = tuple(
            (
                await self._session.scalars(
                    select(RetrievalAttempt)
                    .where(RetrievalAttempt.bundle_id == bundle.bundle_id)
                    .order_by(RetrievalAttempt.attempt_number)
                )
            ).all()
        )
        selection_rows = await self._session.execute(
            select(RetrievalSelection, RetrievalCandidate)
            .join(RetrievalCandidate, RetrievalCandidate.candidate_id == RetrievalSelection.candidate_id)
            .where(RetrievalSelection.bundle_id == bundle.bundle_id)
            .order_by(RetrievalSelection.selection_order)
        )
        selections = tuple(
            BundleHydrationSelection(
                selection_id=selection.selection_id,
                child_chunk_id=selection.child_chunk_id,
                parent_chunk_id=selection.parent_chunk_id,
                neighbor_chunk_ids=tuple(UUID(value) for value in selection.neighbor_chunk_ids),
                source_id=selection.source_id,
                source_version_id=selection.source_version_id,
                content_hash=selection.content_hash,
                domain=RetrievalDomain(candidate.domain),
                citation_ref=selection.citation_ref,
                selection_order=selection.selection_order,
            )
            for selection, candidate in selection_rows.tuples()
        )
        return BundleHydrationProjection(
            bundle=RetrievalBundleRef(
                bundle_id=bundle.bundle_id,
                tenant_id=bundle.tenant_id,
                case_id=bundle.case_id,
                run_id=bundle.run_id,
                turn_id=bundle.turn_id,
                purpose=RetrievalPurpose(bundle.purpose),
                input_fingerprint=bundle.input_fingerprint,
                request_signature=bundle.request_signature,
                attempts=tuple(_attempt_ref(attempt) for attempt in attempts),
                selected_chunk_ids=tuple(selection.child_chunk_id for selection in selections),
                embedding_config_version=bundle.embedding_config_version,
                retrieval_config_version=bundle.retrieval_config_version,
                integrity_hash=bundle.integrity_hash,
            ),
            selections=selections,
            finalized=True,
        )

    # 1. 输入：调用方传入的 self、bundle_id、tenant_id、case_id、run_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RetrievalBundleRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 RetrievalBundle；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _mutable_bundle(
        self,
        bundle_id: UUID,
        *,
        tenant_id: UUID | None = None,
        case_id: UUID | None = None,
        run_id: UUID | None = None,
    ) -> RetrievalBundle:
        filters = [RetrievalBundle.bundle_id == bundle_id]
        if tenant_id is not None:
            filters.append(RetrievalBundle.tenant_id == tenant_id)
        if case_id is not None:
            filters.append(RetrievalBundle.case_id == case_id)
        if run_id is not None:
            filters.append(RetrievalBundle.run_id == run_id)
        bundle: RetrievalBundle | None = await self._session.scalar(
            select(RetrievalBundle).where(*filters).with_for_update()
        )
        if bundle is None:
            raise RetrievalBundleStateError("retrieval Bundle was not found in the trusted scope")
        if bundle.finalized:
            raise RetrievalBundleStateError("a finalized retrieval Bundle is immutable")
        return bundle

    # 1. 输入：调用方传入的 self、attempt_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RetrievalBundleRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 RetrievalBundle；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _mutable_bundle_for_attempt(self, attempt_id: UUID) -> RetrievalBundle:
        bundle: RetrievalBundle | None = await self._session.scalar(
            select(RetrievalBundle)
            .join(RetrievalAttempt, RetrievalAttempt.bundle_id == RetrievalBundle.bundle_id)
            .where(RetrievalAttempt.attempt_id == attempt_id)
            .with_for_update()
        )
        if bundle is None:
            raise RetrievalBundleStateError("retrieval attempt was not found")
        if bundle.finalized:
            raise RetrievalBundleStateError("a finalized retrieval Bundle is immutable")
        return bundle

    # 1. 输入：调用方传入的 self、candidate_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RetrievalBundleRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 RetrievalBundle；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _mutable_bundle_for_candidate(self, candidate_id: UUID) -> RetrievalBundle:
        bundle: RetrievalBundle | None = await self._session.scalar(
            select(RetrievalBundle)
            .join(RetrievalAttempt, RetrievalAttempt.bundle_id == RetrievalBundle.bundle_id)
            .join(RetrievalCandidate, RetrievalCandidate.attempt_id == RetrievalAttempt.attempt_id)
            .where(RetrievalCandidate.candidate_id == candidate_id)
            .with_for_update()
        )
        if bundle is None:
            raise RetrievalBundleStateError("retrieval candidate was not found")
        if bundle.finalized:
            raise RetrievalBundleStateError("a finalized retrieval Bundle is immutable")
        return bundle


# 1. 输入：调用方传入的 attempt。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 RetrievalAttemptRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _attempt_ref(attempt: RetrievalAttempt) -> RetrievalAttemptRef:
    if attempt.attempt_number not in (1, 2):
        raise RetrievalBundleStateError("durable retrieval attempt number is invalid")
    attempt_number: Literal[1, 2] = 1 if attempt.attempt_number == 1 else 2
    return RetrievalAttemptRef(
        attempt_id=attempt.attempt_id,
        kind=QueryAttemptKind(attempt.kind),
        attempt_number=attempt_number,
        parent_attempt_id=attempt.parent_attempt_id,
        query_fingerprint=attempt.query_fingerprint,
        fingerprint_key_version=attempt.fingerprint_key_version,
        canonicalization_version=attempt.canonicalization_version,
        rewrite_reason_code=attempt.rewrite_reason_code,
    )


# 1. 输入：调用方传入的 bundle、attempts、candidates、selections。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _integrity_hash(
    bundle: RetrievalBundle,
    attempts: tuple[RetrievalAttempt, ...],
    candidates: tuple[RetrievalCandidate, ...],
    selections: tuple[RetrievalSelection, ...],
) -> str:
    payload = {
        "bundle_id": str(bundle.bundle_id),
        "tenant_id": str(bundle.tenant_id),
        "case_id": str(bundle.case_id),
        "run_id": str(bundle.run_id),
        "turn_id": str(bundle.turn_id),
        "input_fingerprint": bundle.input_fingerprint,
        "request_signature": bundle.request_signature,
        "attempts": [
            {
                "id": str(item.attempt_id),
                "number": item.attempt_number,
                "kind": item.kind,
                "parent": str(item.parent_attempt_id) if item.parent_attempt_id else None,
                "fingerprint": item.query_fingerprint,
                "rewrite_reason": item.rewrite_reason_code,
            }
            for item in attempts
        ],
        "candidates": [
            {
                "id": str(item.candidate_id),
                "attempt": str(item.attempt_id),
                "entity": item.entity_id,
                "chunk": str(item.chunk_id),
                "source_version": str(item.source_version_id),
                "hash": item.content_hash,
            }
            for item in candidates
        ],
        "selections": [
            {
                "id": str(item.selection_id),
                "candidate": str(item.candidate_id),
                "order": item.selection_order,
                "chunk": str(item.child_chunk_id),
                "source_version": str(item.source_version_id),
                "hash": item.content_hash,
            }
            for item in selections
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _reject_forbidden_text(value: Mapping[str, object]) -> None:
    forbidden = {"canonical_text", "document_text", "prompt", "query", "query_text", "search_text"}
    for key, item in value.items():
        if key.lower() in forbidden:
            raise RetrievalBundleStateError("retrieval Bundle records cannot persist text content")
        if isinstance(item, Mapping):
            _reject_forbidden_text(item)
