"""Report client-breaking changes between two OpenAPI JSON documents."""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

HTTP_METHODS = frozenset({"delete", "get", "head", "options", "patch", "post", "put", "trace"})


# 1. 输入：调用方传入的 baseline、candidate。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def find_breaking_changes(*, baseline: Mapping[str, object], candidate: Mapping[str, object]) -> tuple[str, ...]:
    """Return deterministic, client-breaking path/method/body/field changes.

    Request compatibility rejects newly required existing fields. Response compatibility rejects
    fields that disappear or become optional because existing clients may depend on them.
    """
    changes: list[str] = []
    baseline_paths = _mapping(baseline.get("paths"))
    candidate_paths = _mapping(candidate.get("paths"))
    for path in sorted(baseline_paths):
        baseline_item = _mapping(baseline_paths[path])
        if path not in candidate_paths:
            changes.append(f"removed path: {path}")
            continue
        candidate_item = _mapping(candidate_paths[path])
        for method in sorted(name for name in baseline_item if name.casefold() in HTTP_METHODS):
            baseline_operation = _mapping(baseline_item[method])
            candidate_operation = _mapping(candidate_item.get(method))
            operation_name = f"{method.upper()} {path}"
            if not candidate_operation:
                changes.append(f"removed method: {operation_name}")
                continue
            changes.extend(
                _compare_request_fields(
                    operation_name, baseline_operation, candidate_operation, baseline, candidate
                )
            )
            changes.extend(
                _compare_response_fields(
                    operation_name, baseline_operation, candidate_operation, baseline, candidate
                )
            )
    return tuple(sorted(changes))


# 1. 输入：调用方传入的 operation_name、baseline_operation、candidate_operation、baseline_document、candidate_document。
# 2. 逻辑：比较候选结果与基准结果，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 list[str]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _compare_request_fields(
    operation_name: str,
    baseline_operation: Mapping[str, object],
    candidate_operation: Mapping[str, object],
    baseline_document: Mapping[str, object],
    candidate_document: Mapping[str, object],
) -> list[str]:
    changes: list[str] = []
    baseline_content = _content_schemas(baseline_operation.get("requestBody"), baseline_document)
    candidate_content = _content_schemas(candidate_operation.get("requestBody"), candidate_document)
    for media_type, baseline_shape in baseline_content.items():
        candidate_shape = candidate_content.get(media_type)
        if candidate_shape is None:
            changes.append(f"removed request body: {operation_name} {media_type}")
            continue
        changes.extend(
            _compare_fields(
                prefix=f"{operation_name} {media_type}",
                baseline_shape=baseline_shape,
                candidate_shape=candidate_shape,
                kind="request",
            )
        )
    return changes


# 1. 输入：调用方传入的 operation_name、baseline_operation、candidate_operation、baseline_document、candidate_document。
# 2. 逻辑：比较候选结果与基准结果，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 list[str]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _compare_response_fields(
    operation_name: str,
    baseline_operation: Mapping[str, object],
    candidate_operation: Mapping[str, object],
    baseline_document: Mapping[str, object],
    candidate_document: Mapping[str, object],
) -> list[str]:
    changes: list[str] = []
    baseline_responses = _mapping(baseline_operation.get("responses"))
    candidate_responses = _mapping(candidate_operation.get("responses"))
    for status in sorted(baseline_responses):
        candidate_response = _mapping(candidate_responses.get(status))
        if not candidate_response:
            changes.append(f"removed response status: {operation_name} {status}")
            continue
        baseline_content = _content_schemas(baseline_responses[status], baseline_document)
        candidate_content = _content_schemas(candidate_response, candidate_document)
        for media_type, baseline_shape in baseline_content.items():
            candidate_shape = candidate_content.get(media_type)
            if candidate_shape is None:
                changes.append(f"removed response body: {operation_name} {status} {media_type}")
                continue
            changes.extend(
                _compare_fields(
                    prefix=f"{operation_name} {status} {media_type}",
                    baseline_shape=baseline_shape,
                    candidate_shape=candidate_shape,
                    kind="response",
                )
            )
    return changes


# 1. 输入：调用方传入的 value、document。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, tuple[dict[str, object], set[str]]]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _content_schemas(value: object, document: Mapping[str, object]) -> dict[str, tuple[dict[str, object], set[str]]]:
    content = _mapping(_mapping(value).get("content"))
    return {
        media_type: _object_shape(_mapping(media).get("schema"), document)
        for media_type, media in content.items()
        if _mapping(media).get("schema") is not None
    }


# 1. 输入：调用方传入的 schema、document。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[dict[str, object], set[str]]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _object_shape(schema: object, document: Mapping[str, object]) -> tuple[dict[str, object], set[str]]:
    resolved = _resolve_schema(schema, document)
    properties: dict[str, object] = {}
    required: set[str] = set()
    for part in (*_schema_all_of(resolved), resolved):
        properties.update(_mapping(part.get("properties")))
        required.update(_string_set(part.get("required")))
    return properties, required


# 1. 输入：调用方传入的 schema、document。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _resolve_schema(schema: object, document: Mapping[str, object]) -> dict[str, object]:
    value = _mapping(schema)
    reference = value.get("$ref")
    if not isinstance(reference, str) or not reference.startswith("#/"):
        return value
    target: object = document
    for segment in reference.removeprefix("#/").split("/"):
        target = _mapping(target).get(segment)
        if target is None:
            return value
    return _resolve_schema(target, document)


# 1. 输入：调用方传入的 schema。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[dict[str, object], ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _schema_all_of(schema: Mapping[str, object]) -> tuple[dict[str, object], ...]:
    return tuple(_mapping(item) for item in _sequence(schema.get("allOf")))


# 1. 输入：调用方传入的 prefix、baseline_shape、candidate_shape、kind。
# 2. 逻辑：比较候选结果与基准结果，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 list[str]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _compare_fields(
    *,
    prefix: str,
    baseline_shape: tuple[dict[str, object], set[str]],
    candidate_shape: tuple[dict[str, object], set[str]],
    kind: str,
) -> list[str]:
    baseline_properties, baseline_required = baseline_shape
    candidate_properties, candidate_required = candidate_shape
    changes: list[str] = []
    for field in sorted(baseline_properties):
        if field not in candidate_properties:
            changes.append(f"removed {kind} field: {prefix} {field}")
            continue
        if kind == "request" and field not in baseline_required and field in candidate_required:
            changes.append(f"request field became required: {prefix} {field}")
        if kind == "response" and field in baseline_required and field not in candidate_required:
            changes.append(f"response field became optional: {prefix} {field}")
    return changes


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _mapping(value: object) -> dict[str, object]:
    return dict(value) if isinstance(value, Mapping) else {}


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[object, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _sequence(value: object) -> tuple[object, ...]:
    return tuple(value) if isinstance(value, list) else ()


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 set[str]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _string_set(value: object) -> set[str]:
    return {item for item in _sequence(value) if isinstance(item, str)}


# 1. 输入：调用方传入的 path。
# 2. 逻辑：加载受控数据集、配置或状态，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _load_spec(path: Path) -> dict[str, object]:
    try:
        value: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read OpenAPI JSON: {path}") from error
    if not isinstance(value, dict):
        raise ValueError(f"OpenAPI root must be an object: {path}")
    return value


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def main() -> None:
    parser = argparse.ArgumentParser(description="Check an OpenAPI candidate for client-breaking changes")
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument(
        "--allowlist",
        type=Path,
        help="Optional JSON object containing an approved_breaks string array.",
    )
    args = parser.parse_args()
    changes = find_breaking_changes(
        baseline=_load_spec(args.baseline), candidate=_load_spec(args.candidate)
    )
    allowed = _approved_breaks(args.allowlist) if args.allowlist is not None else frozenset()
    changes = tuple(change for change in changes if change not in allowed)
    if changes:
        print("Breaking OpenAPI changes:")
        for change in changes:
            print(f"- {change}")
        raise SystemExit(1)
    print("No breaking OpenAPI changes detected.")


# 1. 输入：调用方传入的 path。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 frozenset[str]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _approved_breaks(path: Path) -> frozenset[str]:
    document = _load_spec(path)
    values = document.get("approved_breaks")
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise ValueError("OpenAPI allowlist must contain an approved_breaks string array")
    return frozenset(values)


if __name__ == "__main__":
    main()
