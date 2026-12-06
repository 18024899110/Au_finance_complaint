"""Schema-constrained, encrypted conversation-summary inputs and payload protection."""

from __future__ import annotations

import json
from typing import Protocol
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, Field, model_validator


class SummaryStatement(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str = Field(min_length=1)
    source_message_ids: tuple[UUID, ...] = Field(min_length=1)

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 SummaryStatement 所属的业务约束。
    # 3. 输出：返回签名约定的 SummaryStatement；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @model_validator(mode="after")
    def cannot_mutate_domain_state(self) -> SummaryStatement:
        _reject_domain_mutation_instruction(self.text)
        return self


class StructuredConversationSummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    user_goals: tuple[str, ...] = Field(default_factory=tuple)
    decisions: tuple[SummaryStatement, ...] = Field(default_factory=tuple)
    open_questions: tuple[SummaryStatement, ...] = Field(default_factory=tuple)
    draft_preferences: tuple[str, ...] = Field(default_factory=tuple)
    prohibited_assumptions: tuple[str, ...] = Field(default_factory=tuple)

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 StructuredConversationSummary 所属的业务约束。
    # 3. 输出：返回签名约定的 StructuredConversationSummary；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @model_validator(mode="after")
    def has_no_domain_mutation_instructions(self) -> StructuredConversationSummary:
        for text in (*self.user_goals, *self.draft_preferences, *self.prohibited_assumptions):
            _reject_domain_mutation_instruction(text)
        return self


class ConversationSummaryProposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    expected_summary_cursor: int = Field(ge=0)
    first_sequence_no: int = Field(ge=1)
    last_sequence_no: int = Field(ge=1)
    structured: StructuredConversationSummary
    natural_summary: str = Field(min_length=1)

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：判断目标是否满足状态条件，并遵守 ConversationSummaryProposal 所属的业务约束。
    # 3. 输出：返回签名约定的 ConversationSummaryProposal；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @model_validator(mode="after")
    def is_forward_only(self) -> ConversationSummaryProposal:
        if self.first_sequence_no > self.last_sequence_no:
            raise ValueError("summary sequence range is invalid")
        if self.first_sequence_no <= self.expected_summary_cursor:
            raise ValueError("summary range overlaps the existing summary cursor")
        _reject_domain_mutation_instruction(self.natural_summary)
        return self


class ProtectedSummaryPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    ciphertext: str = Field(min_length=1)
    key_ref: str = Field(min_length=1)


class SummaryPayloadProtector(Protocol):
    # 1. 输入：调用方传入的 self、tenant_id、plaintext。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 SummaryPayloadProtector 所属的业务约束。
    # 3. 输出：返回签名约定的 ProtectedSummaryPayload；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def protect(self, *, tenant_id: UUID, plaintext: str) -> ProtectedSummaryPayload: ...

    # 1. 输入：调用方传入的 self、tenant_id、payload。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 SummaryPayloadProtector 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def unprotect(self, *, tenant_id: UUID, payload: ProtectedSummaryPayload) -> str: ...


class FernetSummaryPayloadProtector:
    """Development/test encryption adapter; production construction owns the key material."""

    # 1. 输入：调用方传入的 self、key、key_ref。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 FernetSummaryPayloadProtector 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(self, *, key: str, key_ref: str) -> None:
        try:
            self._fernet = Fernet(key.encode("ascii"))
        except (ValueError, TypeError) as error:
            raise ValueError("summary payload key must be a Fernet key") from error
        self._key_ref = key_ref

    # 1. 输入：调用方传入的 self、tenant_id、plaintext。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 FernetSummaryPayloadProtector 所属的业务约束。
    # 3. 输出：返回签名约定的 ProtectedSummaryPayload；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def protect(self, *, tenant_id: UUID, plaintext: str) -> ProtectedSummaryPayload:
        tenant_bound_plaintext = f"{tenant_id}\n{plaintext}"
        return ProtectedSummaryPayload(
            ciphertext=self._fernet.encrypt(tenant_bound_plaintext.encode("utf-8")).decode("ascii"),
            key_ref=self._key_ref,
        )

    # 1. 输入：调用方传入的 self、tenant_id、payload。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 FernetSummaryPayloadProtector 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def unprotect(self, *, tenant_id: UUID, payload: ProtectedSummaryPayload) -> str:
        if payload.key_ref != self._key_ref:
            raise ValueError("summary payload key reference is unavailable")
        try:
            bound_plaintext = self._fernet.decrypt(payload.ciphertext.encode("ascii")).decode("utf-8")
        except InvalidToken as error:
            raise ValueError("summary payload cannot be decrypted") from error
        stored_tenant_id, separator, plaintext = bound_plaintext.partition("\n")
        if separator != "\n" or stored_tenant_id != str(tenant_id):
            raise ValueError("summary payload tenant does not match")
        return plaintext


# 1. 输入：调用方传入的 summary。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def canonical_structured_summary(summary: StructuredConversationSummary) -> str:
    return json.dumps(summary.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))


# 1. 输入：调用方传入的 text。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _reject_domain_mutation_instruction(text: str) -> None:
    forbidden = (
        "evidence status",
        "approval status",
        "permission",
        "hard rule",
        "factual verification",
    )
    if any(term in text.lower() for term in forbidden):
        raise ValueError("conversation summaries cannot instruct domain-state changes")
