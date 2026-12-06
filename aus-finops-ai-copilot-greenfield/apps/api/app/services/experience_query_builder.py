"""Build tenant-experience searches from safe, server-derived case projections."""

from __future__ import annotations

import hashlib
import hmac
import json
import re

from packages.schemas.agent_types import AgentName, AgentNodeId, TrustedRunContext
from packages.schemas.experience import (
    CurrentCaseExperienceProjection,
    ExperienceAgentPurpose,
    ExperienceRequestFingerprint,
    ExperienceSearchRequest,
)

_CONTROLLED_CODE = re.compile(r"^[a-z][a-z0-9]*(?:[._:-][a-z0-9]+)*$")


class ExperienceQueryBuildError(ValueError):
    """A caller attempted to create an experience search outside its governed scope."""


class ExperienceQueryBuilder:
    """Create canonical, reference-safe requests for the optional experience domain.

    The HMAC binds a controlled projection to the trusted tenant, run, actor, Agent and runtime
    configuration. ``case_id`` is intentionally excluded: a Case identifier is neither a search
    feature nor permitted in durable retrieval fingerprints.
    """

    # 1. 输入：调用方传入的 self、fingerprint_key、fingerprint_key_version、canonicalization_version。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceQueryBuilder 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(
        self,
        *,
        fingerprint_key: bytes,
        fingerprint_key_version: str,
        canonicalization_version: str = "experience-query-v1",
    ) -> None:
        if len(fingerprint_key) < 16:
            raise ValueError("experience query fingerprint key must be at least 128 bits")
        if not fingerprint_key_version.strip():
            raise ValueError("experience query fingerprint key version is required")
        if not canonicalization_version.strip():
            raise ValueError("experience query canonicalization version is required")
        self._fingerprint_key = fingerprint_key
        self._fingerprint_key_version = fingerprint_key_version
        self._canonicalization_version = canonicalization_version

    # 1. 输入：调用方传入的 self、trusted_context、case_projection、purpose。
    # 2. 逻辑：组装领域对象或请求数据，并遵守 ExperienceQueryBuilder 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceSearchRequest；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def build(
        self,
        *,
        trusted_context: TrustedRunContext,
        case_projection: CurrentCaseExperienceProjection,
        purpose: ExperienceAgentPurpose,
    ) -> ExperienceSearchRequest:
        self._require_allowed_purpose(trusted_context=trusted_context, purpose=purpose)
        request = ExperienceSearchRequest(
            product_category=_normalize_code(case_projection.product_category, field="product_category"),
            issue_types=_normalize_codes(case_projection.issue_types, field="issue_types"),
            generalized_fact_codes=_normalize_codes(
                case_projection.generalized_fact_codes,
                field="generalized_fact_codes",
            ),
            generalized_amount_bands=_normalize_codes(
                case_projection.generalized_amount_bands,
                field="generalized_amount_bands",
            ),
            relative_time_codes=_normalize_codes(
                case_projection.relative_time_codes,
                field="relative_time_codes",
            ),
            task_purpose=purpose,
        )
        return request.model_copy(
            update={
                "fingerprint": ExperienceRequestFingerprint(
                    digest=self._fingerprint(trusted_context=trusted_context, request=request),
                    key_version=self._fingerprint_key_version,
                    canonicalization_version=self._canonicalization_version,
                )
            }
        )

    # 1. 输入：调用方传入的 self、trusted_context、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceQueryBuilder 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def _fingerprint(
        self, *, trusted_context: TrustedRunContext, request: ExperienceSearchRequest
    ) -> str:
        # Do not add ``case_id`` here. The projection has already removed Case-local identities.
        protected_input = {
            "canonicalization_version": self._canonicalization_version,
            "controlled_request": request.model_dump(mode="json", exclude={"fingerprint"}),
            "trusted_scope": {
                "tenant_id": str(trusted_context.tenant_id),
                "run_id": str(trusted_context.run_id),
                "triggering_actor_id": str(trusted_context.triggering_actor_id),
                "agent": trusted_context.agent.value,
                "node_id": trusted_context.node_id.value,
                "runtime_configuration_hash": trusted_context.runtime_configuration.bundle_hash,
            },
        }
        canonical = json.dumps(
            protected_input,
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        )
        return hmac.new(
            self._fingerprint_key,
            canonical.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    # 1. 输入：调用方传入的 self、trusted_context、request。
    # 2. 逻辑：校验数据、权限或完整性，并遵守 ExperienceQueryBuilder 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def verify(self, *, trusted_context: TrustedRunContext, request: ExperienceSearchRequest) -> None:
        """Reject a request not produced for this trusted scope and configuration."""

        self._require_allowed_purpose(
            trusted_context=trusted_context,
            purpose=request.task_purpose,
        )
        fingerprint = request.fingerprint
        if fingerprint is None:
            raise ExperienceQueryBuildError("experience_request_fingerprint_required")
        if (
            fingerprint.key_version != self._fingerprint_key_version
            or fingerprint.canonicalization_version != self._canonicalization_version
            or not hmac.compare_digest(
                fingerprint.digest,
                self._fingerprint(trusted_context=trusted_context, request=request),
            )
        ):
            raise ExperienceQueryBuildError("experience_request_fingerprint_invalid")

    # 1. 输入：调用方传入的 trusted_context、purpose。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 ExperienceQueryBuilder 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_allowed_purpose(
        *, trusted_context: TrustedRunContext, purpose: ExperienceAgentPurpose
    ) -> None:
        expected = {
            ExperienceAgentPurpose.CASE_QA: (AgentName.CASE_QA, AgentNodeId.CASE_QA),
            ExperienceAgentPurpose.DRAFT: (AgentName.DRAFT, AgentNodeId.DRAFT),
        }[purpose]
        if (trusted_context.agent, trusted_context.node_id) != expected:
            raise ExperienceQueryBuildError("experience_search_purpose_not_allowed_for_agent")


# 1. 输入：调用方传入的 values、field。
# 2. 逻辑：规范化输入数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _normalize_codes(values: tuple[str, ...], *, field: str) -> tuple[str, ...]:
    return tuple(sorted({_normalize_code(value, field=field) for value in values}))


# 1. 输入：调用方传入的 value、field。
# 2. 逻辑：规范化输入数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _normalize_code(value: str, *, field: str) -> str:
    normalized = value.strip().lower()
    if not _CONTROLLED_CODE.fullmatch(normalized):
        raise ExperienceQueryBuildError(f"{field} must contain controlled category codes only")
    return normalized
