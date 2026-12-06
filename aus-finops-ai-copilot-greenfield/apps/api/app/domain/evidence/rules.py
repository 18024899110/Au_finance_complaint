"""Deterministic safety floors applied before Evidence is persisted."""

from dataclasses import dataclass

from packages.schemas.attachment_types import ExtractionQuality
from packages.schemas.evidence_types import (
    EvidenceClaimType,
    Materiality,
    VerificationStatus,
)


@dataclass(frozen=True, slots=True)
class EvidenceFloorResult:
    verification_status: VerificationStatus
    materiality: Materiality
    requires_human_review: bool


# 1. 输入：调用方传入的 source_quality、claim_type、proposed_verification、proposed_materiality。
# 2. 逻辑：应用既定领域规则，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 EvidenceFloorResult；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def apply_evidence_floors(
    *,
    source_quality: ExtractionQuality,
    claim_type: EvidenceClaimType,
    proposed_verification: VerificationStatus,
    proposed_materiality: Materiality,
) -> EvidenceFloorResult:
    """Block low-quality OCR from independently proving a material fact."""
    requires_review = (
        source_quality is ExtractionQuality.LOW_CONFIDENCE_OCR
        and claim_type is EvidenceClaimType.FACT_CLAIM
        and proposed_materiality is Materiality.HIGH
    )
    verification = VerificationStatus.UNVERIFIED if requires_review else proposed_verification
    return EvidenceFloorResult(
        verification_status=verification,
        materiality=proposed_materiality,
        requires_human_review=requires_review,
    )
