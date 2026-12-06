"""Deterministic Draft canonicalization with no database or model dependency."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from hashlib import sha256
from unicodedata import normalize


class DraftCanonicalizationError(ValueError):
    """A Draft cannot be made canonical without changing its structural meaning."""


@dataclass(frozen=True, slots=True)
class CanonicalDraftSection:
    section_key: str
    ordinal: int
    heading_key: str
    text: str


@dataclass(frozen=True, slots=True)
class CanonicalDraftDocument:
    template_key: str
    template_version: int
    sections: tuple[CanonicalDraftSection, ...]
    canonical_content: str
    content_hash: str


# 1. 输入：调用方传入的 template_key、template_version、sections。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 CanonicalDraftDocument；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def canonicalize_draft(
    *,
    template_key: str,
    template_version: int,
    sections: Sequence[CanonicalDraftSection],
) -> CanonicalDraftDocument:
    if not template_key.strip() or template_version < 1:
        raise DraftCanonicalizationError("template_key and positive template_version are required")
    if not sections:
        raise DraftCanonicalizationError("a Draft requires at least one section")
    canonical_sections = tuple(_canonical_section(section) for section in sections)
    if len({section.section_key for section in canonical_sections}) != len(canonical_sections):
        raise DraftCanonicalizationError("Draft section keys must be unique")
    if len({section.ordinal for section in canonical_sections}) != len(canonical_sections):
        raise DraftCanonicalizationError("Draft section ordinals must be unique")
    ordered = tuple(sorted(canonical_sections, key=lambda section: section.ordinal))
    content = "\n\n".join(
        f"[{section.section_key}:{section.heading_key}]\n{section.text}" for section in ordered
    )
    return CanonicalDraftDocument(
        template_key=_canonical_label(template_key, "template_key"),
        template_version=template_version,
        sections=ordered,
        canonical_content=content,
        content_hash=_hash(content),
    )


# 1. 输入：调用方传入的 section。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def canonical_section_hash(section: CanonicalDraftSection) -> str:
    canonical = _canonical_section(section)
    return _hash(f"{canonical.section_key}\n{canonical.heading_key}\n{canonical.text}")


# 1. 输入：调用方传入的 section。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 CanonicalDraftSection；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _canonical_section(section: CanonicalDraftSection) -> CanonicalDraftSection:
    if section.ordinal < 1:
        raise DraftCanonicalizationError("Draft section ordinal must be positive")
    return CanonicalDraftSection(
        section_key=_canonical_label(section.section_key, "section_key"),
        ordinal=section.ordinal,
        heading_key=_canonical_label(section.heading_key, "heading_key"),
        text=_canonical_text(section.text),
    )


# 1. 输入：调用方传入的 value、field_name。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _canonical_label(value: str, field_name: str) -> str:
    normalized = normalize("NFC", value).strip()
    if not normalized:
        raise DraftCanonicalizationError(f"{field_name} is required")
    return normalized


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _canonical_text(value: str) -> str:
    normalized = normalize("NFC", value).replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(line.rstrip(" \t") for line in normalized.split("\n"))


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _hash(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()
