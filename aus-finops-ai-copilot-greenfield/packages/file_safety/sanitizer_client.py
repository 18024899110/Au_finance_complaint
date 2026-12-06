"""Fail-closed HTTP client for the isolated document sanitizer."""
from __future__ import annotations

import asyncio
import hashlib
import json
from typing import cast
from urllib.request import Request, urlopen

from packages.file_safety.contracts import FileKind, SanitizationResult


class SanitizerUnavailable(RuntimeError):
    """The CDR dependency did not return a verifiable sanitized PDF."""


class SanitizerClient:
    # 1. 输入：调用方传入的 self、base_url、timeout_seconds。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 SanitizerClient 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def __init__(self, *, base_url: str, timeout_seconds: float) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds

    # 1. 输入：调用方传入的 self、input_object_ref、expected_input_sha256、detected_kind、preprocessing_config_version。
    # 2. 逻辑：净化不可信文件或文本，并遵守 SanitizerClient 所属的业务约束。
    # 3. 输出：返回签名约定的 SanitizationResult；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def sanitize(
        self,
        *,
        input_object_ref: str,
        expected_input_sha256: str,
        detected_kind: FileKind,
        preprocessing_config_version: str,
    ) -> SanitizationResult:
        try:
            payload = json.dumps(
                {
                    "input_object_ref": input_object_ref,
                    "expected_input_sha256": expected_input_sha256,
                    "detected_kind": detected_kind,
                    "preprocessing_config_version": preprocessing_config_version,
                }
            ).encode("utf-8")
            request = Request(
                f"{self._base_url}/sanitize",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            body = await asyncio.to_thread(_read_response, request, self._timeout_seconds)
            data = json.loads(body)
            result = SanitizationResult(
                sanitized_object_ref=data["sanitized_object_ref"],
                input_sha256=data["input_sha256"],
                output_sha256=data["output_sha256"],
                page_count=data["page_count"],
                manifest=data["manifest"],
            )
        except Exception as error:
            raise SanitizerUnavailable("Document sanitizer did not return a valid result") from error
        if expected_input_sha256 != result.input_sha256:
            raise SanitizerUnavailable("Document sanitizer input checksum mismatch")
        if len(result.output_sha256) != hashlib.sha256().digest_size * 2:
            raise SanitizerUnavailable("Document sanitizer output checksum is malformed")
        return result


# 1. 输入：调用方传入的 request、timeout_seconds。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bytes；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _read_response(request: Request, timeout_seconds: float) -> bytes:
    with urlopen(request, timeout=timeout_seconds) as response:  # noqa: S310
        return cast(bytes, response.read())
