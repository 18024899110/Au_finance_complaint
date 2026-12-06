"""Verify the isolated CUDA reranker runtime without loading a model or business data."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True, slots=True)
class RuntimeProbeResult:
    status: str
    python_version: str
    torch_version: str | None
    torch_cuda_version: str | None
    cuda_available: bool
    device_name: str | None
    device_memory_mib: int | None
    reason_code: str | None
    model_loaded: bool = False
    activation_eligible: bool = False


def probe_runtime() -> RuntimeProbeResult:
    """Return only dependency and device metadata needed to approve the next evaluation step."""
    import sys

    try:
        import torch  # type: ignore[import-not-found]
    except ImportError:
        return RuntimeProbeResult(
            status="failed",
            python_version=sys.version.split()[0],
            torch_version=None,
            torch_cuda_version=None,
            cuda_available=False,
            device_name=None,
            device_memory_mib=None,
            reason_code="torch_runtime_missing",
        )
    if not torch.cuda.is_available():
        return RuntimeProbeResult(
            status="failed",
            python_version=sys.version.split()[0],
            torch_version=torch.__version__,
            torch_cuda_version=torch.version.cuda,
            cuda_available=False,
            device_name=None,
            device_memory_mib=None,
            reason_code="cuda_unavailable",
        )
    properties = torch.cuda.get_device_properties(0)
    return RuntimeProbeResult(
        status="passed",
        python_version=sys.version.split()[0],
        torch_version=torch.__version__,
        torch_cuda_version=torch.version.cuda,
        cuda_available=True,
        device_name=torch.cuda.get_device_name(0),
        device_memory_mib=properties.total_memory // (1024 * 1024),
        reason_code=None,
    )


def main() -> int:
    result = probe_runtime()
    print(json.dumps(asdict(result), sort_keys=True))
    return 0 if result.status == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
