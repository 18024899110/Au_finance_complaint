"""A deliberately opt-in EICAR test executed only inside the isolated profile."""
from __future__ import annotations

import os
import subprocess

import pytest


@pytest.mark.file_safety_integration
@pytest.mark.live_malware
@pytest.mark.skipif(
    not (os.getenv("FILE_SAFETY_INTEGRATION") and os.getenv("FILE_SAFETY_LIVE_MALWARE")),
    reason="requires explicit EICAR authorization in the isolated Docker profile",
)
def test_clamav_detects_runtime_generated_eicar() -> None:
    container_id = subprocess.run(
        ["docker", "compose", "--profile", "file-safety", "ps", "-q", "document-sanitizer"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if not container_id:
        pytest.skip("document-sanitizer is not running")

    script = """
import asyncio

payload = b"X5O!P%" + b"@AP[4\\PZX54(P^)7CC)7}$" + b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"

async def scan() -> None:
    reader, writer = await asyncio.open_connection("clamav", 3310)
    writer.write(b"zINSTREAM\\0" + len(payload).to_bytes(4, "big") + payload + b"\\0\\0\\0\\0")
    await writer.drain()
    print((await reader.readuntil(b"\\0")).decode("utf-8"))
    writer.close()
    await writer.wait_closed()

asyncio.run(scan())
"""
    result = subprocess.run(
        ["docker", "exec", container_id, "python", "-c", script],
        check=True,
        capture_output=True,
        text=True,
    )
    assert "FOUND" in result.stdout
