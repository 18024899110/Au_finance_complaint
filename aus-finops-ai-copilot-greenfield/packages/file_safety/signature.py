"""Content signatures are authoritative over an untrusted filename or declared MIME type."""
from __future__ import annotations

from packages.file_safety.contracts import FileKind, FileSignature

_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_MIME_BY_KIND = {
    FileKind.PDF: "application/pdf",
    FileKind.DOCX: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    FileKind.TXT: "text/plain",
    FileKind.PNG: "image/png",
    FileKind.JPEG: "image/jpeg",
}


# 1. 输入：调用方传入的 content。
# 2. 逻辑：检测输入中的风险、PII 或异常，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 FileSignature；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def detect_signature(content: bytes) -> FileSignature:
    if content.startswith(b"%PDF-"):
        return _signature(FileKind.PDF)
    if content.startswith(b"PK\x03\x04") and b"word/" in content:
        return _signature(FileKind.DOCX)
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return _signature(FileKind.PNG)
    if content.startswith(b"\xff\xd8\xff"):
        return _signature(FileKind.JPEG)
    if content.startswith(_OLE):
        raise ValueError("legacy binary documents are unsupported")
    try:
        content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("unsupported binary file signature") from error
    return _signature(FileKind.TXT)


# 1. 输入：调用方传入的 content、declared_mime_type。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 FileSignature；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def require_supported_signature(content: bytes, declared_mime_type: str | None) -> FileSignature:
    signature = detect_signature(content)
    if declared_mime_type and declared_mime_type != signature.detected_mime_type:
        raise ValueError("declared MIME type does not match the content signature")
    return signature


# 1. 输入：调用方传入的 kind。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 FileSignature；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _signature(kind: FileKind) -> FileSignature:
    return FileSignature(kind=kind, detected_mime_type=_MIME_BY_KIND[kind])
