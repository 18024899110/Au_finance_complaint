"""Untrusted, evaluated privacy-provider interfaces.

Providers return proposals.  They cannot persist business data, access tools, or decide approval.
"""

from typing import Protocol
from uuid import UUID

from packages.schemas.experience import (
    GeneralizationPolicy,
    GeneralizedExperienceInput,
    MinimizedExperienceInput,
    PrivacyDetectionResult,
    PrivacyDetectorPolicy,
    ReidentificationAssessment,
    ReidentificationPolicy,
    SanitizedExperienceCandidate,
)


class PrivacyDetector(Protocol):
    # 1. 输入：调用方传入的 self、minimized_input、policy。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PrivacyDetector 所属的业务约束。
    # 3. 输出：返回签名约定的 PrivacyDetectionResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def detect(
        self, *, minimized_input: MinimizedExperienceInput, policy: PrivacyDetectorPolicy
    ) -> PrivacyDetectionResult: ...


class QuasiIdentifierGeneralizer(Protocol):
    # 1. 输入：调用方传入的 self、detected_input、policy。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 QuasiIdentifierGeneralizer 所属的业务约束。
    # 3. 输出：返回签名约定的 GeneralizedExperienceInput；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def generalize(
        self, *, detected_input: PrivacyDetectionResult, policy: GeneralizationPolicy
    ) -> GeneralizedExperienceInput: ...


class ReidentificationRiskAssessor(Protocol):
    # 1. 输入：调用方传入的 self、candidate、tenant_population_profile_ref、policy。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ReidentificationRiskAssessor 所属的业务约束。
    # 3. 输出：返回签名约定的 ReidentificationAssessment；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def assess(
        self,
        *,
        candidate: SanitizedExperienceCandidate,
        tenant_population_profile_ref: UUID,
        policy: ReidentificationPolicy,
    ) -> ReidentificationAssessment: ...
