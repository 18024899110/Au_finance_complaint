"""Strict loader and leakage checks for the experience evaluation Gold Set."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packages.goldset.experience.contracts import ExperienceEvaluationExample
from packages.goldset.protocol import DatasetPartition


class ExperienceDatasetError(ValueError):
    """The experience dataset is incomplete, tampered with, or leaks source groups."""


@dataclass(frozen=True, slots=True)
class ExperienceDataset:
    dataset_id: str
    version: str
    governance_basis: str
    dataset_hash: str
    protocol_hash: str
    examples: tuple[ExperienceEvaluationExample, ...]

    # 1. 输入：调用方传入的 self、partitions。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 ExperienceDataset 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[ExperienceEvaluationExample, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def examples_for(self, partitions: frozenset[DatasetPartition]) -> tuple[ExperienceEvaluationExample, ...]:
        return tuple(example for example in self.examples if example.split_role in partitions)


# 1. 输入：调用方传入的 manifest_path。
# 2. 逻辑：加载受控数据集、配置或状态，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ExperienceDataset；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def load_dataset(manifest_path: Path) -> ExperienceDataset:
    payload = _load_object(manifest_path)
    examples_path = manifest_path.parent / _required_string(payload, "examples_file")
    raw = examples_path.read_bytes()
    expected_examples_hash = _required_string(payload, "examples_sha256")
    if _sha256(raw) != expected_examples_hash:
        raise ExperienceDatasetError("examples file hash does not match manifest")
    examples = tuple(
        ExperienceEvaluationExample.model_validate_json(line)
        for line in raw.decode("utf-8").splitlines()
        if line.strip()
    )
    dataset = ExperienceDataset(
        dataset_id=_required_string(payload, "dataset_id"),
        version=_required_string(payload, "version"),
        governance_basis=_required_string(payload, "governance_basis"),
        dataset_hash=_required_string(payload, "dataset_sha256"),
        protocol_hash=_required_string(payload, "experiment_protocol_sha256"),
        examples=examples,
    )
    _validate(dataset)
    canonical = {
        "dataset_id": dataset.dataset_id,
        "version": dataset.version,
        "governance_basis": dataset.governance_basis,
        "examples_file": _required_string(payload, "examples_file"),
        "examples_sha256": expected_examples_hash,
        "experiment_protocol_sha256": dataset.protocol_hash,
    }
    if dataset.dataset_hash != _sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()):
        raise ExperienceDatasetError("dataset hash does not match canonical manifest")
    return dataset


# 1. 输入：调用方传入的 dataset。
# 2. 逻辑：验证输入、报告或交付门禁，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _validate(dataset: ExperienceDataset) -> None:
    if not dataset.examples:
        raise ExperienceDatasetError("dataset must contain at least one example")
    if not any(value in dataset.governance_basis.casefold() for value in ("synthetic", "rights-cleared")):
        raise ExperienceDatasetError("dataset governance basis must be synthetic or rights-cleared")
    partitions = {example.split_role for example in dataset.examples}
    if partitions != set(DatasetPartition):
        raise ExperienceDatasetError("dataset must cover every Plan 01 partition")
    groups: dict[DatasetPartition, set[str]] = {}
    for example in dataset.examples:
        groups.setdefault(example.split_role, set()).add(example.source_group_id)
    values = tuple(groups.values())
    for index, left in enumerate(values):
        for right in values[index + 1 :]:
            if left & right:
                raise ExperienceDatasetError("source groups cannot span dataset partitions")


# 1. 输入：调用方传入的 path。
# 2. 逻辑：加载受控数据集、配置或状态，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, Any]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _load_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ExperienceDatasetError("cannot read experience manifest") from error
    if not isinstance(value, dict):
        raise ExperienceDatasetError("experience manifest must be an object")
    return value


# 1. 输入：调用方传入的 payload、name。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _required_string(payload: dict[str, Any], name: str) -> str:
    value = payload.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ExperienceDatasetError(f"manifest field {name} must be non-empty")
    return value


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()
