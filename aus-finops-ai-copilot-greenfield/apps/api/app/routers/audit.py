# ruff: noqa: B008
"""Scope-filtered, metadata-only audit events."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.db.session import get_session
from apps.api.app.dependencies import get_current_actor
from apps.api.app.models.agent_harness import CaseFactCurrentManifest, CaseFactScan
from apps.api.app.models.attachment import CaseAttachment, SourceChunk, SourcePage
from apps.api.app.models.compliance import (
    ComplianceEvaluation,
    ComplianceFinding,
    ComplianceFindingEvidence,
)
from apps.api.app.models.conversation import (
    AgentRun,
    Conversation,
    ConversationMessage,
)
from apps.api.app.models.draft import DraftVersion
from apps.api.app.models.draft_review import (
    DraftApprovalDecision,
    DraftApprovalSubmission,
    DraftReviewTask,
    DraftReviewTaskEvent,
    DraftReviewTaskState,
)
from apps.api.app.models.evidence import (
    DraftCitation,
    EvidenceEvent,
    EvidenceItem,
    EvidenceRelation,
    EvidenceSource,
    EvidenceSourceVersion,
    EvidenceSourceViewReceipt,
    HumanAttestation,
)
from apps.api.app.models.export import (
    ExportArtifact,
    ExportJob,
)
from apps.api.app.models.retrieval_bundle import RetrievalBundle
from apps.api.app.models.security import AuditLog
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.audit import AuditEventListResponse, AuditEventProjection
from apps.api.app.security.authorization import AuthorizationService
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied, has_base_permission
from apps.api.app.security.types import AuthorizedActor, ResourceType

router = APIRouter(tags=["audit"])

_CASE_OBJECT_TYPES = frozenset(
    {
        "case",
        "case_attachment",
        "source_page",
        "source_chunk",
        "evidence_item",
        "evidence_event",
        "evidence_relation",
        "evidence_source_version",
        "evidence_source_view_receipt",
        "human_attestation",
        "draft_citation_set",
        "draft_version",
        "draft_review_task",
        "draft_approval_submission",
        "draft_approval_decision",
        "draft_approval_invalidation",
        "draft_review_task_state",
        "draft_review_task_event",
        "conversation",
        "conversation_message",
        "agent_run",
        "export_job",
        "export_artifact",
        "retrieval_bundle",
        "case_fact_scan",
        "case_fact_current_manifest",
        "compliance_finding_evidence",
        "compliance_evaluation",
        "compliance_finding",
        "compliance_finding_disposition",
    }
)


# 1. 输入：HTTP 调用方传入的 session、tenant_id、authorized_case_ids、rows，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 set[str]；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
async def _authorized_case_object_ids(
    *, session: AsyncSession, tenant_id: UUID, authorized_case_ids: set[UUID], rows: list[AuditLog]
) -> set[str]:
    """Resolve content-bearing audit object IDs to the actor's granted Case scope."""
    allowed_cases = {str(case_id) for case_id in authorized_case_ids}
    scoped_ids = {str(case_id) for case_id in authorized_case_ids}

    # 1. 输入：HTTP 调用方传入的 object_type、object_column、case_column、tenant_column，以及认证和租户上下文。
    # 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
    # 3. 输出：返回签名约定的 None；业务异常转换为约定的 HTTP 错误响应。
    # 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
    async def add_lookup(
        *,
        object_type: str,
        object_column: Any,
        case_column: Any,
        tenant_column: Any,
    ) -> None:
        ids: set[UUID] = set()
        for row in rows:
            if row.object_type != object_type:
                continue
            try:
                ids.add(UUID(row.object_id))
            except ValueError:
                continue
        if not ids:
            return
        pairs = (
            await session.execute(
                select(object_column, case_column).where(
                    tenant_column == tenant_id,
                    object_column.in_(ids),
                )
            )
        ).all()
        scoped_ids.update(
            str(object_id)
            for object_id, case_id in pairs
            if str(case_id) in allowed_cases
        )

    await add_lookup(
        object_type="case_attachment",
        object_column=CaseAttachment.attachment_id,
        case_column=CaseAttachment.case_id,
        tenant_column=CaseAttachment.tenant_id,
    )
    await add_lookup(
        object_type="source_page",
        object_column=SourcePage.page_id,
        case_column=SourcePage.case_id,
        tenant_column=SourcePage.tenant_id,
    )
    await add_lookup(
        object_type="source_chunk",
        object_column=SourceChunk.chunk_id,
        case_column=SourceChunk.case_id,
        tenant_column=SourceChunk.tenant_id,
    )
    await add_lookup(
        object_type="evidence_item",
        object_column=EvidenceItem.evidence_id,
        case_column=EvidenceItem.case_id,
        tenant_column=EvidenceItem.tenant_id,
    )
    await add_lookup(
        object_type="evidence_event",
        object_column=EvidenceEvent.event_id,
        case_column=EvidenceEvent.case_id,
        tenant_column=EvidenceEvent.tenant_id,
    )
    await add_lookup(
        object_type="evidence_relation",
        object_column=EvidenceRelation.relation_id,
        case_column=EvidenceRelation.case_id,
        tenant_column=EvidenceRelation.tenant_id,
    )
    await add_lookup(
        object_type="evidence_source_view_receipt",
        object_column=EvidenceSourceViewReceipt.source_view_receipt_id,
        case_column=EvidenceSourceViewReceipt.case_id,
        tenant_column=EvidenceSourceViewReceipt.tenant_id,
    )
    await add_lookup(
        object_type="human_attestation",
        object_column=HumanAttestation.attestation_id,
        case_column=HumanAttestation.case_id,
        tenant_column=HumanAttestation.tenant_id,
    )
    await add_lookup(
        object_type="draft_citation_set",
        object_column=DraftCitation.citation_id,
        case_column=DraftCitation.case_id,
        tenant_column=DraftCitation.tenant_id,
    )
    await add_lookup(
        object_type="draft_version",
        object_column=DraftVersion.draft_version_id,
        case_column=DraftVersion.case_id,
        tenant_column=DraftVersion.tenant_id,
    )
    await add_lookup(
        object_type="draft_review_task",
        object_column=DraftReviewTask.task_id,
        case_column=DraftReviewTask.case_id,
        tenant_column=DraftReviewTask.tenant_id,
    )
    await add_lookup(
        object_type="draft_review_task_state",
        object_column=DraftReviewTaskState.task_id,
        case_column=DraftReviewTaskState.case_id,
        tenant_column=DraftReviewTaskState.tenant_id,
    )
    await add_lookup(
        object_type="draft_approval_submission",
        object_column=DraftApprovalSubmission.submission_id,
        case_column=DraftApprovalSubmission.case_id,
        tenant_column=DraftApprovalSubmission.tenant_id,
    )
    await add_lookup(
        object_type="conversation",
        object_column=Conversation.conversation_id,
        case_column=Conversation.case_id,
        tenant_column=Conversation.tenant_id,
    )
    await add_lookup(
        object_type="agent_run",
        object_column=AgentRun.run_id,
        case_column=AgentRun.case_id,
        tenant_column=AgentRun.tenant_id,
    )
    await add_lookup(
        object_type="export_job",
        object_column=ExportJob.export_job_id,
        case_column=ExportJob.case_id,
        tenant_column=ExportJob.tenant_id,
    )
    await add_lookup(
        object_type="retrieval_bundle",
        object_column=RetrievalBundle.bundle_id,
        case_column=RetrievalBundle.case_id,
        tenant_column=RetrievalBundle.tenant_id,
    )
    await add_lookup(
        object_type="case_fact_scan",
        object_column=CaseFactScan.fact_scan_id,
        case_column=CaseFactScan.case_id,
        tenant_column=CaseFactScan.tenant_id,
    )
    await add_lookup(
        object_type="case_fact_current_manifest",
        object_column=CaseFactCurrentManifest.current_manifest_id,
        case_column=CaseFactCurrentManifest.case_id,
        tenant_column=CaseFactCurrentManifest.tenant_id,
    )
    await add_lookup(
        object_type="compliance_finding_evidence",
        object_column=ComplianceFindingEvidence.finding_evidence_id,
        case_column=ComplianceFindingEvidence.case_id,
        tenant_column=ComplianceFindingEvidence.tenant_id,
    )

    # 1. 输入：HTTP 调用方传入的 object_type、object_column、case_column、tenant_column、join_model、join_on，以及认证和租户上下文。
    # 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
    # 3. 输出：返回签名约定的 None；业务异常转换为约定的 HTTP 错误响应。
    # 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
    async def add_joined_lookup(
        *, object_type: str, object_column: Any, case_column: Any, tenant_column: Any, join_model: Any, join_on: Any
    ) -> None:
        ids: set[UUID] = set()
        for row in rows:
            if row.object_type != object_type:
                continue
            try:
                ids.add(UUID(row.object_id))
            except ValueError:
                continue
        if not ids:
            return
        pairs = (
            await session.execute(
                select(object_column, case_column)
                .join(join_model, join_on)
                .where(tenant_column == tenant_id, object_column.in_(ids))
            )
        ).all()
        scoped_ids.update(
            str(object_id)
            for object_id, case_id in pairs
            if str(case_id) in allowed_cases
        )

    await add_joined_lookup(
        object_type="evidence_source_version",
        object_column=EvidenceSourceVersion.source_version_id,
        case_column=EvidenceSource.case_id,
        tenant_column=EvidenceSourceVersion.tenant_id,
        join_model=EvidenceSource,
        join_on=(
            (EvidenceSource.tenant_id == EvidenceSourceVersion.tenant_id)
            & (EvidenceSource.source_id == EvidenceSourceVersion.source_id)
        ),
    )
    await add_joined_lookup(
        object_type="draft_review_task_event",
        object_column=DraftReviewTaskEvent.event_id,
        case_column=DraftReviewTask.case_id,
        tenant_column=DraftReviewTaskEvent.tenant_id,
        join_model=DraftReviewTask,
        join_on=(
            (DraftReviewTask.tenant_id == DraftReviewTaskEvent.tenant_id)
            & (DraftReviewTask.task_id == DraftReviewTaskEvent.task_id)
        ),
    )
    await add_joined_lookup(
        object_type="compliance_evaluation",
        object_column=ComplianceEvaluation.evaluation_id,
        case_column=DraftVersion.case_id,
        tenant_column=ComplianceEvaluation.tenant_id,
        join_model=DraftVersion,
        join_on=(
            (DraftVersion.tenant_id == ComplianceEvaluation.tenant_id)
            & (DraftVersion.draft_version_id == ComplianceEvaluation.draft_version_id)
        ),
    )
    await add_joined_lookup(
        object_type="compliance_finding",
        object_column=ComplianceFinding.finding_id,
        case_column=DraftVersion.case_id,
        tenant_column=ComplianceFinding.tenant_id,
        join_model=DraftVersion,
        join_on=(
            (DraftVersion.tenant_id == ComplianceFinding.tenant_id)
            & (DraftVersion.draft_version_id == ComplianceFinding.draft_version_id)
        ),
    )
    await add_joined_lookup(
        object_type="export_artifact",
        object_column=ExportArtifact.artifact_id,
        case_column=ExportJob.case_id,
        tenant_column=ExportArtifact.tenant_id,
        join_model=ExportJob,
        join_on=(
            (ExportJob.tenant_id == ExportArtifact.tenant_id)
            & (ExportJob.export_job_id == ExportArtifact.export_job_id)
        ),
    )

    decision_ids: set[UUID] = set()
    for row in rows:
        if row.object_type != "draft_approval_decision":
            continue
        try:
            decision_ids.add(UUID(row.object_id))
        except ValueError:
            continue
    if decision_ids:
        pairs = (
            await session.execute(
                select(DraftApprovalDecision.decision_id, DraftVersion.case_id)
                .join(
                    DraftVersion,
                    (DraftVersion.tenant_id == DraftApprovalDecision.tenant_id)
                    & (DraftVersion.draft_version_id == DraftApprovalDecision.draft_version_id),
                )
                .where(
                    DraftApprovalDecision.tenant_id == tenant_id,
                    DraftApprovalDecision.decision_id.in_(decision_ids),
                )
            )
        ).all()
        scoped_ids.update(
            str(object_id)
            for object_id, case_id in pairs
            if str(case_id) in allowed_cases
        )

    message_ids: set[UUID] = set()
    for row in rows:
        if row.object_type != "conversation_message":
            continue
        try:
            message_ids.add(UUID(row.object_id))
        except ValueError:
            continue
    if message_ids:
        pairs = (
            await session.execute(
                select(ConversationMessage.message_id, Conversation.case_id)
                .join(Conversation, Conversation.conversation_id == ConversationMessage.conversation_id)
                .where(
                    Conversation.tenant_id == tenant_id,
                    ConversationMessage.message_id.in_(message_ids),
                )
            )
        ).all()
        scoped_ids.update(
            str(object_id)
            for object_id, case_id in pairs
            if str(case_id) in allowed_cases
        )
    return scoped_ids


# 1. 输入：HTTP 调用方传入的 actor、session，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 AuditEventListResponse；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.get("/api/v1/audit/events", response_model=AuditEventListResponse)
async def list_audit_events(
    actor: AuthorizedActor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
) -> AuditEventListResponse:
    authorization = AuthorizationService(SecurityRepository(session))
    operational = has_base_permission(actor, Permission.AUDIT_READ_OPERATIONAL)
    case_audit = has_base_permission(actor, Permission.AUDIT_READ_CASE)
    if not operational and not case_audit:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="access_denied")

    authorized_case_ids: set[UUID] = set()
    if case_audit:
        try:
            authorized_case_ids = set(
                (
                    await session.scalars(
                        authorization.authorized_resource_ids(
                            actor=actor,
                            resource_type=ResourceType.CASE,
                            permission=Permission.AUDIT_READ_CASE,
                        )
                    )
                ).all()
            )
        except AuthorizationDenied:
            authorized_case_ids = set()

    rows = list(
        (
            await session.scalars(
            select(AuditLog)
            .where(AuditLog.tenant_id == actor.tenant_id)
            .order_by(AuditLog.created_at.desc(), AuditLog.audit_id.desc())
            .limit(100)
            )
        ).all()
    )
    scoped_object_ids = await _authorized_case_object_ids(
        session=session,
        tenant_id=actor.tenant_id,
        authorized_case_ids=authorized_case_ids,
        rows=rows,
    )
    events: list[AuditEventProjection] = []
    for row in rows:
        if row.object_type in _CASE_OBJECT_TYPES:
            if not case_audit or row.object_id not in scoped_object_ids:
                continue
        elif not operational:
            continue
        events.append(
            AuditEventProjection(
                audit_id=row.audit_id,
                action=row.action,
                object_type=row.object_type,
                object_id=row.object_id,
                data_classification=row.data_classification,
                event_version=row.event_version,
                created_at=row.created_at,
            )
        )
    return AuditEventListResponse(events=tuple(events))
