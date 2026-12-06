"""Fail-closed OCR client returning exactly page-level quality records."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from typing import cast
from urllib.request import Request, urlopen

from packages.file_safety.contracts import OcrPage, OcrResult, PageOcrQuality


class OcrUnavailable(RuntimeError):
    """The OCR dependency did not return a valid page-level result."""


class OcrClient:
    # 1. 输入：调用方传入的 self、base_url、timeout_seconds。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 OcrClient 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def __init__(self, *, base_url: str, timeout_seconds: float) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds

    # 1. 输入：调用方传入的 self、sanitized_object_ref、expected_pdf_sha256、expected_page_count、preprocessing_config_version。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 OcrClient 所属的业务约束。
    # 3. 输出：返回签名约定的 OcrResult；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def extract(
        self,
        *,
        sanitized_object_ref: str,
        expected_pdf_sha256: str,
        expected_page_count: int,
        preprocessing_config_version: str,
    ) -> OcrResult:
        try:
            payload = json.dumps(
                {
                    "sanitized_object_ref": sanitized_object_ref,
                    "expected_pdf_sha256": expected_pdf_sha256,
                    "expected_page_count": expected_page_count,
                    "preprocessing_config_version": preprocessing_config_version,
                }
            ).encode("utf-8")
            request = Request(
                f"{self._base_url}/ocr",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with_response = await asyncio.to_thread(_read_response, request, self._timeout_seconds)
            data = json.loads(with_response)
            result = OcrResult(
                pages=tuple(_parse_page(page) for page in data["pages"])
            )
        except Exception as error:
            raise OcrUnavailable("OCR did not return valid page-level quality") from error
        if len(result.pages) != expected_page_count:
            raise OcrUnavailable("OCR page count does not match the sanitized PDF")
        if tuple(page.quality.page_number for page in result.pages) != tuple(
            range(1, expected_page_count + 1)
        ):
            raise OcrUnavailable("OCR pages are not a complete ordered page-level record")
        return result


# 1. 输入：调用方传入的 request、timeout_seconds。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bytes；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _read_response(request: Request, timeout_seconds: float) -> bytes:
    with urlopen(request, timeout=timeout_seconds) as response:  # noqa: S310
        return cast(bytes, response.read())


# 1. 输入：调用方传入的 value。
# 2. 逻辑：解析受控输入为结构化结果，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 OcrPage；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _parse_page(value: object) -> OcrPage:
    if not isinstance(value, Mapping):
        raise ValueError("OCR page is not an object")
    if any(isinstance(key, str) and "confidence" in key.casefold() for key in value):
        raise ValueError("OCR page contains prohibited confidence detail")
    quality_payload = {name: value[name] for name in PageOcrQuality.model_fields}
    text = value.get("canonical_text", "")
    language = value.get("detected_language")
    locator = value.get("structure_locator", {})
    if not isinstance(text, str) or language is not None and not isinstance(language, str):
        raise ValueError("OCR page text metadata is invalid")
    if not isinstance(locator, dict):
        raise ValueError("OCR page structure locator is invalid")
    return OcrPage(
        quality=PageOcrQuality.model_validate(quality_payload),
        canonical_text=text,
        detected_language=language,
        structure_locator=locator,
    )
