"""The only model-visible historical-experience search Tool handler."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from apps.api.app.services.experience_query_builder import ExperienceQueryBuilder
from apps.api.app.services.experience_retrieval_service import ExperienceRetrievalService
from packages.schemas.agent_types import AgentName, TrustedRunContext
from packages.schemas.experience import CurrentCaseExperienceProjection, ExperienceAgentPurpose
from packages.schemas.tool_types import AgentToolName, ToolExecutionResult


class _NoArguments(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class _ExperienceItemPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    sanitized_text: str
    outcome_category: str
    material_difference_summary: str
    applicability_limits: tuple[str, ...]


class _ExperienceSearchPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    no_applicable_experience: bool
    degraded: bool
    reason_codes: tuple[str, ...]
    items: tuple[_ExperienceItemPayload, ...]


class CurrentCaseExperienceProjectionProvider(Protocol):
    # 1. 输入：调用方传入的 self、context。
    # 2. 逻辑：加载持久化或外部数据，并遵守 CurrentCaseExperienceProjectionProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 CurrentCaseExperienceProjection；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def load(self, *, context: TrustedRunContext) -> CurrentCaseExperienceProjection: ...


@dataclass(frozen=True, slots=True)
class ExperienceSearchTool:
    """Builds the query from trusted state; the model supplies no scope or desired outcome."""

    retrieval: ExperienceRetrievalService
    query_builder: ExperienceQueryBuilder
    projection_provider: CurrentCaseExperienceProjectionProvider
    name: AgentToolName = AgentToolName.SEARCH_TENANT_CASE_EXPERIENCES
    input_schema: type[BaseModel] = _NoArguments
    output_schema: type[BaseModel] = _ExperienceSearchPayload

    # 1. 输入：调用方传入的 self、context、validated_arguments。
    # 2. 逻辑：执行受控的后台工作，并遵守 ExperienceSearchTool 所属的业务约束。
    # 3. 输出：返回签名约定的 ToolExecutionResult；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def execute(
        self, *, context: TrustedRunContext, validated_arguments: BaseModel
    ) -> ToolExecutionResult:
        del validated_arguments
        purpose = _purpose(context.agent)
        projection = await self.projection_provider.load(context=context)
        request = self.query_builder.build(
            trusted_context=context,
            case_projection=projection,
            purpose=purpose,
        )
        result = await self.retrieval.search(trusted_context=context, request=request)
        payload = _ExperienceSearchPayload(
            no_applicable_experience=result.no_applicable_experience,
            degraded=result.degraded,
            reason_codes=result.reason_codes,
            items=tuple(
                _ExperienceItemPayload(
                    sanitized_text=item.sanitized_text,
                    outcome_category=item.outcome_category,
                    material_difference_summary=item.material_difference_summary,
                    applicability_limits=item.applicability_limits,
                )
                for item in result.result_items
            ),
        ).model_dump(mode="json")
        return ToolExecutionResult(
            call_id=uuid4(),
            tool_name=self.name,
            status="completed",
            untrusted_payload=payload,
            output_fingerprint=_fingerprint(payload),
        )


# 1. 输入：调用方传入的 agent。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ExperienceAgentPurpose；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _purpose(agent: AgentName) -> ExperienceAgentPurpose:
    if agent is AgentName.CASE_QA:
        return ExperienceAgentPurpose.CASE_QA
    if agent is AgentName.DRAFT:
        return ExperienceAgentPurpose.DRAFT
    raise PermissionError("experience_search_agent_not_authorized")


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _fingerprint(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
