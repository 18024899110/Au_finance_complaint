"""Versioned Draft template contracts independent of persistence."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from apps.api.app.domain.drafts.canonicalization import CanonicalDraftSection


class DraftTemplateError(ValueError):
    """A Draft's sections do not satisfy its immutable template contract."""


@dataclass(frozen=True, slots=True)
class DraftTemplateSection:
    key: str
    ordinal: int
    heading_key: str
    required: bool


@dataclass(frozen=True, slots=True)
class DraftTemplateContract:
    template_key: str
    version: int
    rendering_config_ref: str
    sections: tuple[DraftTemplateSection, ...]

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftTemplateContract 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __post_init__(self) -> None:
        if not self.template_key or self.version < 1 or not self.rendering_config_ref:
            raise DraftTemplateError("template identity and rendering configuration are required")
        if len({section.key for section in self.sections}) != len(self.sections):
            raise DraftTemplateError("template section keys must be unique")
        if len({section.ordinal for section in self.sections}) != len(self.sections):
            raise DraftTemplateError("template section ordinals must be unique")

    # 1. 输入：调用方传入的 self、sections。
    # 2. 逻辑：验证输入和业务约束，并遵守 DraftTemplateContract 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def validate_sections(self, sections: Sequence[CanonicalDraftSection]) -> None:
        expected = {section.key: section for section in self.sections}
        actual = {section.section_key: section for section in sections}
        if set(actual).difference(expected) or set(expected).difference(actual):
            raise DraftTemplateError("Draft sections must exactly match the template")
        for key, specification in expected.items():
            section = actual[key]
            if section.ordinal != specification.ordinal or section.heading_key != specification.heading_key:
                raise DraftTemplateError("Draft section ordering and headings must match the template")
            if specification.required and not section.text:
                raise DraftTemplateError("required Draft sections cannot be empty")


DEVELOPMENT_TEMPLATE_V1 = DraftTemplateContract(
    template_key="complaint_response_v1",
    version=1,
    rendering_config_ref="development-template-v1",
    sections=(
        DraftTemplateSection("opening", 1, "opening", True),
        DraftTemplateSection("complaint_summary", 2, "complaint_summary", True),
        DraftTemplateSection("timeline", 3, "timeline", True),
        DraftTemplateSection("assessment", 4, "assessment", True),
        DraftTemplateSection("outcome", 5, "outcome", True),
        DraftTemplateSection("next_steps", 6, "next_steps", True),
        DraftTemplateSection("closing", 7, "closing", True),
    ),
)
