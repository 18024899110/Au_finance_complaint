"""Reference-only Context Manifest construction."""

from __future__ import annotations

import hashlib
import json
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from packages.schemas.agent_types import AgentName
from packages.schemas.context_types import (
    ContextManifestRef,
    ContextReference,
    EphemeralContextSection,
)


class ContextManifestEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    entry_number: int = Field(ge=1)
    reference: ContextReference
    token_count: int = Field(ge=0)


class BuiltContextManifest(BaseModel):
    """The durable projection never contains the section text it describes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ref: ContextManifestRef
    entries: tuple[ContextManifestEntry, ...]


# 1. 输入：调用方传入的 agent、prompt_bundle_id、context_policy_id、tokenizer_version、sections。
# 2. 逻辑：组装上下文、请求或领域对象，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 BuiltContextManifest；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def build_context_manifest(
    *,
    agent: AgentName,
    prompt_bundle_id: UUID,
    context_policy_id: UUID,
    tokenizer_version: str,
    sections: tuple[EphemeralContextSection, ...],
) -> BuiltContextManifest:
    references = tuple(
        (reference, section.token_count)
        for section in sections
        for reference in section.references
    )
    entries = tuple(
        ContextManifestEntry(entry_number=index, reference=reference, token_count=token_count)
        for index, (reference, token_count) in enumerate(references, start=1)
    )
    token_count = sum(section.token_count for section in sections)
    manifest_hash = _manifest_hash(
        agent=agent,
        prompt_bundle_id=prompt_bundle_id,
        context_policy_id=context_policy_id,
        tokenizer_version=tokenizer_version,
        entries=entries,
        token_count=token_count,
    )
    return BuiltContextManifest(
        ref=ContextManifestRef(
            context_manifest_id=uuid4(),
            agent=agent,
            prompt_bundle_id=prompt_bundle_id,
            context_policy_id=context_policy_id,
            tokenizer_version=tokenizer_version,
            reference_count=len(entries),
            token_count=token_count,
            manifest_hash=manifest_hash,
        ),
        entries=entries,
    )


# 1. 输入：调用方传入的 agent、prompt_bundle_id、context_policy_id、tokenizer_version、entries、token_count。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _manifest_hash(
    *,
    agent: AgentName,
    prompt_bundle_id: UUID,
    context_policy_id: UUID,
    tokenizer_version: str,
    entries: tuple[ContextManifestEntry, ...],
    token_count: int,
) -> str:
    payload = {
        "agent": agent.value,
        "prompt_bundle_id": str(prompt_bundle_id),
        "context_policy_id": str(context_policy_id),
        "tokenizer_version": tokenizer_version,
        "entries": [entry.model_dump(mode="json") for entry in entries],
        "token_count": token_count,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()
