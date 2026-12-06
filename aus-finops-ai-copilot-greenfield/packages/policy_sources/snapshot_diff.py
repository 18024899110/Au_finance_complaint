"""Content-free structural diffs for immutable official policy snapshots."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import date
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SnapshotSectionHash(BaseModel):
    """One normalized section locator and its canonical content hash."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    section_key: str = Field(min_length=1)
    content_hash: str = Field(min_length=1)


class SnapshotStructure(BaseModel):
    """Canonical structure supplied by the safe document-processing pipeline."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sections: tuple[SnapshotSectionHash, ...]
    effective_from: date
    effective_to: date | None = None
    safety_finding_codes: tuple[str, ...] = ()

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 SnapshotStructure 所属的业务约束。
    # 3. 输出：返回签名约定的 SnapshotStructure；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    @model_validator(mode="after")
    def section_keys_are_unique(self) -> SnapshotStructure:
        keys = tuple(section.section_key for section in self.sections)
        if len(set(keys)) != len(keys):
            raise ValueError("snapshot section keys must be unique")
        return self


class SnapshotDiff(BaseModel):
    """A durable comparison result with no executable markup or source text."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    previous_snapshot_id: UUID | None
    candidate_snapshot_id: UUID
    added_section_hashes: tuple[str, ...]
    removed_section_hashes: tuple[str, ...]
    changed_section_hashes: tuple[str, ...]
    effective_date_changed: bool
    safety_finding_codes: tuple[str, ...]
    integrity_hash: str = Field(min_length=1)


# 1. 输入：调用方传入的 previous_snapshot_id、candidate_snapshot_id、previous、candidate。
# 2. 逻辑：组装结构化对象、请求或结果，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 SnapshotDiff；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def build_snapshot_diff(
    *,
    previous_snapshot_id: UUID | None,
    candidate_snapshot_id: UUID,
    previous: SnapshotStructure | None,
    candidate: SnapshotStructure,
) -> SnapshotDiff:
    """Compare canonical hashes deterministically without retaining source text."""
    before = {} if previous is None else {section.section_key: section.content_hash for section in previous.sections}
    after = {section.section_key: section.content_hash for section in candidate.sections}
    added = tuple(sorted(after[key] for key in after.keys() - before.keys()))
    removed = tuple(sorted(before[key] for key in before.keys() - after.keys()))
    changed = tuple(sorted(after[key] for key in after.keys() & before.keys() if after[key] != before[key]))
    effective_date_changed = previous is not None and (
        previous.effective_from != candidate.effective_from or previous.effective_to != candidate.effective_to
    )
    safety_finding_codes = tuple(sorted(set(candidate.safety_finding_codes)))
    integrity_values: dict[str, object] = {
        "previous_snapshot_id": str(previous_snapshot_id) if previous_snapshot_id else None,
        "candidate_snapshot_id": str(candidate_snapshot_id),
        "added_section_hashes": added,
        "removed_section_hashes": removed,
        "changed_section_hashes": changed,
        "effective_date_changed": effective_date_changed,
        "safety_finding_codes": safety_finding_codes,
    }
    return SnapshotDiff(
        previous_snapshot_id=previous_snapshot_id,
        candidate_snapshot_id=candidate_snapshot_id,
        added_section_hashes=added,
        removed_section_hashes=removed,
        changed_section_hashes=changed,
        effective_date_changed=effective_date_changed,
        safety_finding_codes=safety_finding_codes,
        integrity_hash=_integrity_hash(integrity_values),
    )


# 1. 输入：调用方传入的 values。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _integrity_hash(values: Mapping[str, object]) -> str:
    encoded = json.dumps(values, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return hashlib.sha256(encoded).hexdigest()
