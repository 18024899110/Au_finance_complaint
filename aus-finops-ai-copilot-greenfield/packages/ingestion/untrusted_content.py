"""Deterministic detection of document text that must remain untrusted data."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, PositiveInt


class UntrustedContentConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: str = Field(min_length=1, max_length=128)
    instruction_markers: tuple[str, ...]


class UntrustedContentFinding(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    page_number: PositiveInt
    marker: str
    config_version: str


# 1. 输入：调用方传入的 page_number、text、config。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[UntrustedContentFinding, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def find_instruction_content(
    *, page_number: int, text: str, config: UntrustedContentConfig
) -> tuple[UntrustedContentFinding, ...]:
    lower_text = text.casefold()
    return tuple(
        UntrustedContentFinding(
            page_number=page_number,
            marker=marker,
            config_version=config.version,
        )
        for marker in config.instruction_markers
        if marker and marker.casefold() in lower_text
    )
