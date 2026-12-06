"""Small fail-closed client for the local ClamAV daemon."""
from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from typing import Protocol


class ClamAvUnavailable(RuntimeError):
    """ClamAV did not produce an authoritative clean or threat result."""


class ClamAvThreatDetected(RuntimeError):
    """ClamAV found malware in the untrusted input."""


class _Reader(Protocol):
    # 1. 输入：调用方传入的 self、separator。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 _Reader 所属的业务约束。
    # 3. 输出：返回签名约定的 bytes；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def readuntil(self, separator: bytes) -> bytes: ...


class _Writer(Protocol):
    # 1. 输入：调用方传入的 self、data。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 _Writer 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def write(self, data: bytes) -> None: ...

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 _Writer 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def drain(self) -> None: ...

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 _Writer 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def close(self) -> None: ...

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 _Writer 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def wait_closed(self) -> None: ...


Connection = tuple[_Reader, _Writer]
Connector = Callable[[], Connection | Awaitable[Connection]]


class ClamAvClient:
    # 1. 输入：调用方传入的 self、host、port、timeout_seconds、connector。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 ClamAvClient 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def __init__(
        self, *, host: str, port: int, timeout_seconds: float, connector: Connector | None = None
    ) -> None:
        self._host = host
        self._port = port
        self._timeout_seconds = timeout_seconds
        self._connector = connector

    # 1. 输入：调用方传入的 self、content。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 ClamAvClient 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def scan_bytes(self, content: bytes) -> None:
        if not content:
            raise ValueError("ClamAV requires non-empty content")
        try:
            reader, writer = await self._connect()
            writer.write(b"zINSTREAM\x00" + len(content).to_bytes(4, "big") + content + b"\x00\x00\x00\x00")
            await asyncio.wait_for(writer.drain(), timeout=self._timeout_seconds)
            response = await asyncio.wait_for(reader.readuntil(b"\x00"), timeout=self._timeout_seconds)
        except ClamAvThreatDetected:
            raise
        except Exception as error:
            raise ClamAvUnavailable("ClamAV scan did not complete") from error
        finally:
            if "writer" in locals():
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:
                    pass
        if b"FOUND" in response:
            raise ClamAvThreatDetected("ClamAV identified a threat")
        if not response.endswith(b"OK\x00"):
            raise ClamAvUnavailable("ClamAV returned an invalid scan result")

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 ClamAvClient 所属的业务约束。
    # 3. 输出：返回签名约定的 Connection；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def _connect(self) -> Connection:
        result: Connection | Awaitable[Connection]
        if self._connector is None:
            result = asyncio.open_connection(self._host, self._port)
        else:
            result = self._connector()
        return await result if inspect.isawaitable(result) else result
