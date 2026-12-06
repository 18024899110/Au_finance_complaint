"""Export the current FastAPI OpenAPI description as stable canonical JSON."""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping
from pathlib import Path

from fastapi import FastAPI


# 1. 输入：调用方传入的 value、field_name。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 object；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def canonical_openapi(value: object, *, field_name: str | None = None) -> object:
    """Sort object keys and OpenAPI's order-insensitive scalar arrays."""
    if isinstance(value, Mapping):
        return {
            str(key): canonical_openapi(item, field_name=str(key))
            for key, item in sorted(value.items(), key=lambda item: str(item[0]))
        }
    if isinstance(value, list):
        canonical = [canonical_openapi(item) for item in value]
        if field_name in {"enum", "required"} and all(
            isinstance(item, (bool, float, int, str)) or item is None for item in canonical
        ):
            return sorted(canonical, key=lambda item: json.dumps(item, sort_keys=True))
        return canonical
    return value


# 1. 输入：调用方传入的 app、output。
# 2. 逻辑：导出结构化结果或报告，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def export_openapi(*, app: FastAPI, output: Path) -> None:
    """Write one canonical snapshot without changing the application or its routes."""
    canonical = canonical_openapi(app.openapi())
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(canonical, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 FastAPI；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _application() -> FastAPI:
    from apps.api.app.main import app

    return app


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def main() -> None:
    parser = argparse.ArgumentParser(description="Export the Greenfield FastAPI OpenAPI snapshot")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    export_openapi(app=_application(), output=args.output)


if __name__ == "__main__":
    main()
