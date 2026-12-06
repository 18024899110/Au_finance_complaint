"""Deterministic rules for Agent-proposed Evidence."""
from __future__ import annotations

from dataclasses import dataclass

from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from packages.schemas.attachment_types import ExtractionQuality
from packages.schemas.evidence_types import (
    EvidenceClaimType,
    ProposedEvidenceItem,
    VerificationStatus,
)


class EvidencePolicyError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class EvidencePolicyDecision:
    verification_status: VerificationStatus
    extraction_quality: ExtractionQuality


class EvidencePolicy:
    """Keep Evidence authority in deterministic code, never in an Agent proposal."""

    # 1. 输入：调用方传入的 self、source、source_version、proposal。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 EvidencePolicy 所属的业务约束。
    # 3. 输出：返回签名约定的 EvidencePolicyDecision；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def decide_for_attachment(
        self,
        *,
        source: EvidenceSource,
        source_version: EvidenceSourceVersion,
        proposal: ProposedEvidenceItem,
    ) -> EvidencePolicyDecision:
        if source.source_kind != "attachment" or source.source_role != "attachment":
            raise EvidencePolicyError("Agent Evidence source is not a Case attachment")
        if source.lifecycle_status != "active":
            raise EvidencePolicyError("Evidence source is not active")
        if source.current_source_version_id != source_version.source_version_id:
            raise EvidencePolicyError("Evidence source version is not current")
        if source_version.processing_status not in {"ready", "ready_with_warning"}:
            raise EvidencePolicyError("Evidence source version is not ready")
        if proposal.claim_type is EvidenceClaimType.POLICY_RULE:
            raise EvidencePolicyError("Case attachments cannot create policy Evidence")
        quality_value = source_version.extraction_quality
        if quality_value is None:
            raise EvidencePolicyError("Evidence source version has no approved extraction quality")
        try:
            quality = ExtractionQuality(quality_value)
        except ValueError as error:
            raise EvidencePolicyError("Evidence source version has no approved extraction quality") from error

        # Agent output is always an unverified extraction. Human attestation has a separate service.
        return EvidencePolicyDecision(
            verification_status=VerificationStatus.UNVERIFIED,
            extraction_quality=quality,
        )
