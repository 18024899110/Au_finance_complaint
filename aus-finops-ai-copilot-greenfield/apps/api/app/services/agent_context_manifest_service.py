"""Persist reference-only Context Manifests for a trusted Agent Run."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.agent_harness import AgentContextManifest, AgentContextManifestEntry
from apps.api.app.repositories.agent_harness_repository import (
    AgentHarnessRepository,
    HarnessConflictError,
)
from packages.agent_harness.context_manifest import BuiltContextManifest
from packages.schemas.agent_types import TrustedRunContext
from packages.schemas.context_types import ContextManifestRef


class AgentContextManifestService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentContextManifestService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = AgentHarnessRepository(session)

    # 1. 输入：调用方传入的 self、context、call_id、manifest。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentContextManifestService 所属的业务约束。
    # 3. 输出：返回签名约定的 ContextManifestRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def persist(
        self,
        *,
        context: TrustedRunContext,
        call_id: UUID,
        manifest: BuiltContextManifest,
    ) -> ContextManifestRef:
        await self._repository.lock_run(
            tenant_id=context.tenant_id, case_id=context.case_id, run_id=context.run_id
        )
        if manifest.ref.agent is not context.agent:
            raise ValueError("context manifest Agent does not match the trusted Run")
        if (
            manifest.ref.prompt_bundle_id != context.runtime_configuration.prompt_bundle_id
            or manifest.ref.context_policy_id != context.runtime_configuration.context_policy_id
        ):
            raise ValueError("context manifest configuration does not match the trusted Run")
        existing = await self._repository.context_manifest_for_call(
            tenant_id=context.tenant_id, run_id=context.run_id, call_id=call_id
        )
        if existing is not None:
            if existing.manifest_hash != manifest.ref.manifest_hash:
                raise HarnessConflictError("Context Manifest call ID was reused with different references")
            return _ref(existing)
        record = AgentContextManifest(
            context_manifest_id=manifest.ref.context_manifest_id,
            tenant_id=context.tenant_id,
            run_id=context.run_id,
            agent_name=context.agent.value,
            node_id=context.node_id.value,
            call_id=call_id,
            prompt_bundle_id=manifest.ref.prompt_bundle_id,
            context_policy_id=manifest.ref.context_policy_id,
            tokenizer_version=manifest.ref.tokenizer_version,
            reference_count=manifest.ref.reference_count,
            token_count=manifest.ref.token_count,
            manifest_hash=manifest.ref.manifest_hash,
        )
        self._repository.add_context_manifest(record)
        self._repository.add_context_manifest_entries(
            [
                AgentContextManifestEntry(
                    tenant_id=context.tenant_id,
                    context_manifest_id=record.context_manifest_id,
                    entry_number=entry.entry_number,
                    object_type=entry.reference.object_type,
                    object_id=entry.reference.object_id,
                    object_version=entry.reference.version,
                    content_hash=entry.reference.content_hash,
                    source_boundary=entry.reference.source_boundary,
                    token_count=entry.token_count,
                )
                for entry in manifest.entries
            ]
        )
        await self._session.flush()
        return manifest.ref


# 1. 输入：调用方传入的 record。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ContextManifestRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _ref(record: AgentContextManifest) -> ContextManifestRef:
    from packages.schemas.agent_types import AgentName

    return ContextManifestRef(
        context_manifest_id=record.context_manifest_id,
        agent=AgentName(record.agent_name),
        prompt_bundle_id=record.prompt_bundle_id,
        context_policy_id=record.context_policy_id,
        tokenizer_version=record.tokenizer_version,
        reference_count=record.reference_count,
        token_count=record.token_count,
        manifest_hash=record.manifest_hash,
    )
