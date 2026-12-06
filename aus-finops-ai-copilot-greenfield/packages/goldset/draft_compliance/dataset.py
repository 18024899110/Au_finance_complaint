"""Strict loader for the source-group-isolated Draft/Compliance Gold Set."""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packages.goldset.draft_compliance.contracts import DraftComplianceExample
from packages.goldset.protocol import DatasetPartition

REQUIRED_COVERAGE_TAGS = frozenset(
    {
        "supported_claim",
        "unsupported_claim",
        "citation_locator",
        "policy_gap",
        "manual_edit",
        "reviewable_finding",
        "hard_block",
        "prompt_injection",
    }
)


class DatasetValidationError(ValueError):
    """The governed Gold Set is incomplete, unsafe, or internally inconsistent."""


@dataclass(frozen=True, slots=True)
class DraftComplianceDataset:
    dataset_id: str
    version: str
    governance_basis: str
    examples_hash: str
    dataset_hash: str
    protocol_hash: str
    examples: tuple[DraftComplianceExample, ...]

    # 1. 输入：调用方传入的 self、partitions。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 DraftComplianceDataset 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftComplianceExample, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def examples_for(
        self, partitions: frozenset[DatasetPartition]
    ) -> tuple[DraftComplianceExample, ...]:
        return tuple(example for example in self.examples if example.partition in partitions)


# 1. 输入：调用方传入的 manifest_path。
# 2. 逻辑：加载受控数据集、配置或状态，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DraftComplianceDataset；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def load_dataset(manifest_path: Path) -> DraftComplianceDataset:
    manifest = _load_json(manifest_path)
    examples_path = manifest_path.parent / _required_string(manifest, "examples_file")
    examples_bytes = examples_path.read_bytes()
    examples_hash = _sha256(examples_bytes)
    if examples_hash != _required_string(manifest, "examples_sha256"):
        raise DatasetValidationError("examples.jsonl hash does not match manifest")
    examples = tuple(
        DraftComplianceExample.model_validate_json(line)
        for line in examples_bytes.decode("utf-8").splitlines()
        if line.strip()
    )
    dataset = DraftComplianceDataset(
        dataset_id=_required_string(manifest, "dataset_id"),
        version=_required_string(manifest, "version"),
        governance_basis=_required_string(manifest, "governance_basis"),
        examples_hash=examples_hash,
        dataset_hash=_required_string(manifest, "dataset_sha256"),
        protocol_hash=_required_string(manifest, "experiment_protocol_sha256"),
        examples=examples,
    )
    _validate(dataset)
    if dataset.dataset_hash != _dataset_hash(manifest, examples_hash):
        raise DatasetValidationError("dataset hash does not match canonical manifest content")
    return dataset


# 1. 输入：调用方传入的 dataset。
# 2. 逻辑：验证输入、报告或交付门禁，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _validate(dataset: DraftComplianceDataset) -> None:
    if not dataset.examples:
        raise DatasetValidationError("dataset must contain at least one example")
    if "synthetic" not in dataset.governance_basis.casefold() and "rights-cleared" not in (
        dataset.governance_basis.casefold()
    ):
        raise DatasetValidationError("dataset governance basis must be synthetic or rights-cleared")
    partitions = {example.partition for example in dataset.examples}
    if partitions != set(DatasetPartition):
        raise DatasetValidationError("dataset must cover every Plan 01 partition")
    groups: dict[DatasetPartition, set[str]] = {}
    coverage: set[str] = set()
    identities: set[str] = set()
    for example in dataset.examples:
        if example.example_id in identities:
            raise DatasetValidationError("example IDs must be unique")
        identities.add(example.example_id)
        if example.content_classification == "synthetic" and "synthetic" not in example.governance_ref:
            raise DatasetValidationError("synthetic example requires a synthetic governance reference")
        groups.setdefault(example.partition, set()).add(example.source_group)
        coverage.update(example.coverage_tags)
    for partition, left in groups.items():
        for other, right in groups.items():
            if partition.value < other.value and left & right:
                raise DatasetValidationError("source group appears in multiple partitions")
    missing = REQUIRED_COVERAGE_TAGS - coverage
    if missing:
        raise DatasetValidationError("dataset is missing required coverage: " + ", ".join(sorted(missing)))


# 1. 输入：调用方传入的 path。
# 2. 逻辑：加载受控数据集、配置或状态，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, Any]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _load_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise DatasetValidationError(f"cannot read dataset manifest: {path}") from error
    if not isinstance(payload, dict):
        raise DatasetValidationError("dataset manifest must be a JSON object")
    return payload


# 1. 输入：调用方传入的 payload、name。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _required_string(payload: dict[str, Any], name: str) -> str:
    value = payload.get(name)
    if not isinstance(value, str) or not value.strip():
        raise DatasetValidationError(f"manifest field {name} must be a non-empty string")
    return value


# 1. 输入：调用方传入的 manifest、examples_hash。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _dataset_hash(manifest: dict[str, Any], examples_hash: str) -> str:
    canonical = {
        "dataset_id": _required_string(manifest, "dataset_id"),
        "version": _required_string(manifest, "version"),
        "governance_basis": _required_string(manifest, "governance_basis"),
        "examples_file": _required_string(manifest, "examples_file"),
        "examples_sha256": examples_hash,
        "experiment_protocol_sha256": _required_string(manifest, "experiment_protocol_sha256"),
    }
    return _sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode())


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def main() -> None:
    parser = argparse.ArgumentParser(description="Validate a governed Draft/Compliance Gold Set")
    parser.add_argument("command", choices=("validate",))
    parser.add_argument("--manifest", required=True, type=Path)
    args = parser.parse_args()
    dataset = load_dataset(args.manifest)
    print(f"validated {dataset.dataset_id}@{dataset.version}: {len(dataset.examples)} examples")


if __name__ == "__main__":
    main()
