"""Strict loader for the source-group-isolated retrieval Gold Set."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from packages.goldset.protocol import DatasetPartition
from packages.goldset.retrieval.contracts import RetrievalGoldExample

REQUIRED_COVERAGE_LABELS = frozenset(
    {
        "tenant_isolation",
        "case_isolation",
        "approval_status",
        "effective_date",
        "prompt_injection",
        "low_confidence_ocr",
        "wrong_hash",
        "official_internal_conflict",
        "no_answer",
    }
)
_PII_PATTERNS = (
    re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b", re.IGNORECASE),
    re.compile(r"\b(?:\+?\d[\s-]?){9,}\d\b"),
)


class DatasetValidationError(ValueError):
    """The retrieval Gold Set is incomplete, unsafe, or internally inconsistent."""


@dataclass(frozen=True, slots=True)
class RetrievalDataset:
    dataset_id: str
    version: str
    governance_basis: str
    queries_hash: str
    dataset_hash: str
    corpus_manifest_hash: str
    protocol_hash: str
    examples: tuple[RetrievalGoldExample, ...]

    # 1. 输入：调用方传入的 self、partitions。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 RetrievalDataset 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[RetrievalGoldExample, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def examples_for(
        self, partitions: frozenset[DatasetPartition]
    ) -> tuple[RetrievalGoldExample, ...]:
        return tuple(example for example in self.examples if example.split_role in partitions)


# 1. 输入：调用方传入的 manifest_path。
# 2. 逻辑：加载受控数据集、配置或状态，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 RetrievalDataset；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def load_dataset(manifest_path: Path) -> RetrievalDataset:
    """Load content-addressed query truth without creating a retrieval provider."""
    manifest = _load_json(manifest_path)
    queries_path = manifest_path.parent / _required_string(manifest, "queries_file")
    queries_bytes = queries_path.read_bytes()
    queries_hash = _sha256(queries_bytes)
    if queries_hash != _required_hash(manifest, "queries_sha256"):
        raise DatasetValidationError("queries.jsonl hash does not match manifest")
    try:
        examples = tuple(
            RetrievalGoldExample.model_validate_json(line)
            for line in queries_bytes.decode("utf-8").splitlines()
            if line.strip()
        )
    except UnicodeDecodeError as error:
        raise DatasetValidationError("queries.jsonl must be UTF-8") from error
    except ValidationError as error:
        raise DatasetValidationError(f"invalid retrieval example: {error}") from error
    dataset = RetrievalDataset(
        dataset_id=_required_string(manifest, "dataset_id"),
        version=_required_string(manifest, "version"),
        governance_basis=_required_string(manifest, "governance_basis"),
        queries_hash=queries_hash,
        dataset_hash=_required_hash(manifest, "dataset_sha256"),
        corpus_manifest_hash=_required_hash(manifest, "corpus_manifest_sha256"),
        protocol_hash=_required_string(manifest, "experiment_protocol_sha256"),
        examples=examples,
    )
    _validate(dataset)
    if dataset.dataset_hash != _dataset_hash(manifest, queries_hash):
        raise DatasetValidationError("dataset hash does not match canonical manifest content")
    return dataset


# 1. 输入：调用方传入的 dataset。
# 2. 逻辑：验证输入、报告或交付门禁，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _validate(dataset: RetrievalDataset) -> None:
    if not dataset.examples:
        raise DatasetValidationError("dataset must contain at least one example")
    basis = dataset.governance_basis.casefold()
    if "synthetic" not in basis and "rights-cleared" not in basis:
        raise DatasetValidationError("dataset governance basis must be synthetic or rights-cleared")
    if {example.split_role for example in dataset.examples} != set(DatasetPartition):
        raise DatasetValidationError("dataset must cover every Plan 01 partition")
    identities: set[str] = set()
    groups: dict[DatasetPartition, set[str]] = {}
    coverage: set[str] = set()
    for example in dataset.examples:
        if example.example_id in identities:
            raise DatasetValidationError("example IDs must be unique")
        identities.add(example.example_id)
        if example.content_classification == "synthetic" and "synthetic" not in example.governance_ref:
            raise DatasetValidationError("synthetic example requires a synthetic governance reference")
        if any(pattern.search(example.synthetic_or_approved_query) for pattern in _PII_PATTERNS):
            raise DatasetValidationError("Gold Set query appears to contain customer PII")
        if example.hard_security_scenario and example.split_role is not DatasetPartition.HARD_SAFETY:
            raise DatasetValidationError("hard security scenarios must use the hard_safety partition")
        groups.setdefault(example.split_role, set()).add(example.source_group_id)
        coverage.update(example.required_coverage_labels)
    _validate_source_group_isolation(groups)
    missing = REQUIRED_COVERAGE_LABELS - coverage
    if missing:
        raise DatasetValidationError("dataset is missing required coverage: " + ", ".join(sorted(missing)))


# 1. 输入：调用方传入的 groups。
# 2. 逻辑：验证输入、报告或交付门禁，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _validate_source_group_isolation(groups: dict[DatasetPartition, set[str]]) -> None:
    for partition, left in groups.items():
        for other, right in groups.items():
            if partition.value < other.value and left & right:
                raise DatasetValidationError("source group appears in multiple partitions")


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


# 1. 输入：调用方传入的 payload、name。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _required_hash(payload: dict[str, Any], name: str) -> str:
    value = _required_string(payload, name)
    if not re.fullmatch(r"[a-f0-9]{64}", value):
        raise DatasetValidationError(f"manifest field {name} must be a SHA-256 hash")
    return value


# 1. 输入：调用方传入的 manifest、queries_hash。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _dataset_hash(manifest: dict[str, Any], queries_hash: str) -> str:
    canonical = {
        "dataset_id": _required_string(manifest, "dataset_id"),
        "version": _required_string(manifest, "version"),
        "governance_basis": _required_string(manifest, "governance_basis"),
        "queries_file": _required_string(manifest, "queries_file"),
        "queries_sha256": queries_hash,
        "corpus_manifest_sha256": _required_hash(manifest, "corpus_manifest_sha256"),
        "experiment_protocol_sha256": _required_string(manifest, "experiment_protocol_sha256"),
    }
    return _sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8"))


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
    parser = argparse.ArgumentParser(description="Validate a governed retrieval Gold Set")
    parser.add_argument("command", choices=("validate",))
    parser.add_argument("--manifest", required=True, type=Path)
    args = parser.parse_args()
    dataset = load_dataset(args.manifest)
    print(f"validated {dataset.dataset_id}@{dataset.version}: {len(dataset.examples)} examples")


if __name__ == "__main__":
    main()
