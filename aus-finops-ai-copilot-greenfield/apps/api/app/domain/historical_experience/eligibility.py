"""Pure eligibility policy for candidate generation.

No database lookup or guessed cooling-off duration belongs here.  The caller must bind an
approved, versioned policy before scheduling a candidate.
"""

from datetime import datetime

from packages.schemas.experience import (
    CaseEligibilitySnapshot,
    ExperienceEligibilityDecision,
    ExperienceLifecycleStatus,
    TenantExperienceFeatureConfigRef,
)


# 1. 输入：调用方传入的 case_snapshot、feature_config、now。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ExperienceEligibilityDecision；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def evaluate_experience_eligibility(
    *,
    case_snapshot: CaseEligibilitySnapshot,
    feature_config: TenantExperienceFeatureConfigRef,
    now: datetime,
) -> ExperienceEligibilityDecision:
    reasons: list[str] = []
    if not feature_config.enabled:
        reasons.append("feature_disabled")
    if feature_config.kill_switch_active:
        reasons.append("feature_kill_switch_active")
    if case_snapshot.case_status.lower() != "closed":
        reasons.append("case_not_formally_closed")
    if case_snapshot.approved_draft_version_id is None:
        reasons.append("approved_final_draft_missing")
    if case_snapshot.approved_draft_content_hash is None:
        reasons.append("approved_draft_hash_missing")
    if case_snapshot.compliance_evaluation_id is None or not case_snapshot.compliance_passed:
        reasons.append("compliance_not_passed")
    if not case_snapshot.approval_current:
        reasons.append("draft_approval_not_current")
    if case_snapshot.has_reopen_or_appeal:
        reasons.append("case_reopened_or_appealed")
    if case_snapshot.has_reinvestigation:
        reasons.append("case_reinvestigation_active")
    if case_snapshot.has_legal_hold:
        reasons.append("legal_hold_active")
    if case_snapshot.is_quarantined:
        reasons.append("case_quarantined")
    if case_snapshot.is_excluded:
        reasons.append("case_excluded")
    if feature_config.cooling_off_policy_id is None:
        reasons.append("cooling_off_policy_not_approved")

    if reasons:
        return ExperienceEligibilityDecision(
            eligible=False,
            available_at=None,
            lifecycle_status=None,
            reason_codes=tuple(reasons),
            bound_config_version_id=feature_config.config_version_id,
        )
    return ExperienceEligibilityDecision(
        eligible=True,
        # The approved policy resolver supplies the evaluated due time.  This pure function never
        # invents a delay from an unversioned environment variable or a hard-coded default.
        available_at=now,
        lifecycle_status=ExperienceLifecycleStatus.CANDIDATE_GENERATION_PENDING,
        reason_codes=(),
        bound_config_version_id=feature_config.config_version_id,
    )
