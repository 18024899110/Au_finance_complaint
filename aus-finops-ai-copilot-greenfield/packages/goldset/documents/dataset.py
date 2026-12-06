"""Strict loader for the versioned Document/OCR Gold Set manifest."""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packages.goldset.documents.contracts import DocumentOcrPageTruth
from packages.goldset.protocol import DatasetPartition

REQUIRED_COVERAGE_TAGS = frozenset(
    {
        "native_text",
        "scanned_text",
        "mixed_pages",
        "tables",
        "images",
        "rotation",
        "blur",
        "low_contrast",
        "handwriting_unsupported",
        "blank_pages",
        "multilingual_noisy_tokens",
        "maximum_page_boundary",
        "suspicious_instruction_text",
    }
)


class DatasetValidationError(ValueError):
    """The Gold Set manifest is incomplete, unsafe, or inconsistent."""


@dataclass(frozen=True, slots=True)
class DocumentOcrDataset:
    dataset_id: str
    version: str
    governance_basis: str
    pages_hash: str
    dataset_hash: str
    protocol_hash: str
    pages: tuple[DocumentOcrPageTruth, ...]

    # 1. 输入：调用方传入的 self、partitions。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 DocumentOcrDataset 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DocumentOcrPageTruth, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def pages_for(self, partitions: frozenset[DatasetPartition]) -> tuple[DocumentOcrPageTruth, ...]:
        return tuple(page for page in self.pages if page.partition in partitions)


# 1. 输入：调用方传入的 manifest_path。
# 2. 逻辑：加载受控数据集、配置或状态，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DocumentOcrDataset；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def load_dataset(manifest_path: Path) -> DocumentOcrDataset:
    """Load and validate a content-addressed JSON manifest and its JSONL page truth."""
    manifest = _load_json(manifest_path)
    pages_path = manifest_path.parent / _required_string(manifest, "pages_file")
    pages_bytes = pages_path.read_bytes()
    pages_hash = _sha256(pages_bytes)
    if pages_hash != _required_string(manifest, "pages_sha256"):
        raise DatasetValidationError("pages.jsonl hash does not match manifest")

    pages = tuple(
        DocumentOcrPageTruth.model_validate_json(line)
        for line in pages_bytes.decode("utf-8").splitlines()
        if line.strip()
    )
    dataset = DocumentOcrDataset(
        dataset_id=_required_string(manifest, "dataset_id"),
        version=_required_string(manifest, "version"),
        governance_basis=_required_string(manifest, "governance_basis"),
        pages_hash=pages_hash,
        dataset_hash=_required_string(manifest, "dataset_sha256"),
        protocol_hash=_required_string(manifest, "experiment_protocol_sha256"),
        pages=pages,
    )
    _validate_dataset(dataset)
    expected_dataset_hash = _dataset_hash(manifest, pages_hash)
    if dataset.dataset_hash != expected_dataset_hash:
        raise DatasetValidationError("dataset hash does not match canonical manifest content")
    return dataset


# 1. 输入：调用方传入的 dataset。
# 2. 逻辑：验证输入、报告或交付门禁，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _validate_dataset(dataset: DocumentOcrDataset) -> None:
    if not dataset.pages:
        raise DatasetValidationError("dataset must contain at least one page")
    if "synthetic" not in dataset.governance_basis.casefold() and "rights-cleared" not in (
        dataset.governance_basis.casefold()
    ):
        raise DatasetValidationError("dataset governance basis must be synthetic or rights-cleared")
    partitions = {page.partition for page in dataset.pages}
    if partitions != set(DatasetPartition):
        raise DatasetValidationError("dataset must cover every Plan 01 partition")
    source_groups: dict[DatasetPartition, set[str]] = {}
    all_coverage: set[str] = set()
    for page in dataset.pages:
        if page.content_classification == "synthetic" and "synthetic" not in page.governance_ref:
            raise DatasetValidationError("synthetic page requires a synthetic governance reference")
        source_groups.setdefault(page.partition, set()).add(page.source_group)
        all_coverage.update(page.coverage_tags)
    _validate_source_group_isolation(source_groups)
    missing_coverage = REQUIRED_COVERAGE_TAGS - all_coverage
    if missing_coverage:
        raise DatasetValidationError(
            f"dataset is missing required coverage: {', '.join(sorted(missing_coverage))}"
        )
    _validate_page_sequences(dataset.pages)


# 1. 输入：调用方传入的 source_groups。
# 2. 逻辑：验证输入、报告或交付门禁，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _validate_source_group_isolation(
    source_groups: dict[DatasetPartition, set[str]],
) -> None:
    partitions = tuple(source_groups)
    for index, left in enumerate(partitions):
        for right in partitions[index + 1 :]:
            overlap = source_groups[left] & source_groups[right]
            if overlap:
                raise DatasetValidationError(
                    "source group appears in multiple partitions: " + ", ".join(sorted(overlap))
                )


# 1. 输入：调用方传入的 pages。
# 2. 逻辑：验证输入、报告或交付门禁，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _validate_page_sequences(pages: tuple[DocumentOcrPageTruth, ...]) -> None:
    by_document: dict[tuple[DatasetPartition, str], list[int]] = {}
    for page in pages:
        by_document.setdefault((page.partition, page.document_id), []).append(page.page_number)
    for identity, numbers in by_document.items():
        if sorted(numbers) != list(range(1, len(numbers) + 1)):
            raise DatasetValidationError(f"document {identity[1]} pages must start at 1 and be contiguous")


# 1. 输入：调用方传入的 path。
# 2. 逻辑：加载受控数据集、配置或状态，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, Any]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise DatasetValidationError(f"cannot read dataset manifest: {path}") from error
    if not isinstance(value, dict):
        raise DatasetValidationError("dataset manifest must be a JSON object")
    return value


# 1. 输入：调用方传入的 payload、name。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _required_string(payload: dict[str, Any], name: str) -> str:
    value = payload.get(name)
    if not isinstance(value, str) or not value.strip():
        raise DatasetValidationError(f"manifest field {name} must be a non-empty string")
    return value


# 1. 输入：调用方传入的 manifest、pages_hash。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _dataset_hash(manifest: dict[str, Any], pages_hash: str) -> str:
    canonical = {
        "dataset_id": _required_string(manifest, "dataset_id"),
        "version": _required_string(manifest, "version"),
        "governance_basis": _required_string(manifest, "governance_basis"),
        "pages_file": _required_string(manifest, "pages_file"),
        "pages_sha256": pages_hash,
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
    parser = argparse.ArgumentParser(description="Validate a governed Document/OCR Gold Set")
    parser.add_argument("command", choices=("validate",))
    parser.add_argument("--manifest", required=True, type=Path)
    args = parser.parse_args()
    dataset = load_dataset(args.manifest)
    print(f"validated {dataset.dataset_id}@{dataset.version}: {len(dataset.pages)} synthetic/approved pages")


if __name__ == "__main__":
    main()
