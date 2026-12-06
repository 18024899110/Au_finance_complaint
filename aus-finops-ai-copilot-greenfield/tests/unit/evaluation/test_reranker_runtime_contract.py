from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_reranker_runtime_is_a_pinned_cuda_evaluation_environment() -> None:
    dockerfile = (ROOT / "services/reranker-evaluation/Dockerfile").read_text(encoding="utf-8")
    requirements = (ROOT / "services/reranker-evaluation/requirements.lock").read_text(
        encoding="utf-8"
    )

    assert "FROM nvidia/cuda:12.8.0-base-ubuntu24.04" in dockerfile
    assert "USER app" in dockerfile
    assert "PIP_DEFAULT_TIMEOUT=1200" in dockerfile
    assert "PIP_RETRIES=5" in dockerfile
    assert "--mount=type=cache,target=/root/.cache/pip" in dockerfile
    assert "run_local_reranker_probe.py" not in dockerfile
    assert "COPY packages/goldset /app/packages/goldset" in dockerfile
    assert "COPY packages/schemas /app/packages/schemas" in dockerfile
    assert "COPY artifacts/goldset /app/artifacts/goldset" in dockerfile
    assert "torch==2.7.1+cu128" in requirements
    assert "sentence-transformers==4.1.0" in requirements
    assert "transformers==4.51.3" in requirements
    assert "httpx==0.28.1" in requirements
    assert "pymilvus==2.5.5" in requirements


def test_runtime_probe_never_loads_a_model_or_claims_activation() -> None:
    source = (ROOT / "scripts/evaluation/verify_reranker_runtime.py").read_text(encoding="utf-8")

    assert "model_loaded: bool = False" in source
    assert "activation_eligible: bool = False" in source
    assert "CrossEncoder" not in source
    assert "from_pretrained" not in source
