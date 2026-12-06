"""Explicit, versioned configuration for deterministic Parent/Child chunking."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt, model_validator


class ChunkingConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    tokenizer_identity: str = Field(min_length=1, max_length=128)
    parent_max_tokens: PositiveInt
    child_max_tokens: PositiveInt
    child_overlap_tokens: NonNegativeInt
    boundary_policy: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=1, max_length=128)
    search_projection_config_version: str = Field(min_length=1, max_length=128)

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：验证输入和业务约束，并遵守 ChunkingConfig 所属的业务约束。
    # 3. 输出：返回签名约定的 ChunkingConfig；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    @model_validator(mode="after")
    def validate_sizes(self) -> ChunkingConfig:
        if self.child_max_tokens > self.parent_max_tokens:
            raise ValueError("child_max_tokens cannot exceed parent_max_tokens")
        if self.child_overlap_tokens >= self.child_max_tokens:
            raise ValueError("child_overlap_tokens must be smaller than child_max_tokens")
        return self
