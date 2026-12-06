from __future__ import annotations

import json
import re
import subprocess
from typing import cast

import pytest

from tests.support.paths import repository_root

PROJECT_ROOT = repository_root(__file__)


@pytest.fixture(scope="module")
def compose_config() -> dict[str, object]:
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            ".env.example",
            "--profile",
            "api",
            "config",
            "--format",
            "json",
        ],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    # Docker Compose 5 on Windows emits the absolute build context with unescaped
    # backslashes despite declaring JSON output. Normalize only that generated path
    # before parsing; Linux/macOS output is already valid JSON and remains unchanged.
    rendered = re.sub(
        r'("context": ")([^"]+)(")',
        lambda match: f"{match.group(1)}{match.group(2).replace('\\', '/')}{match.group(3)}",
        result.stdout,
    )
    config = json.loads(rendered)
    assert isinstance(config, dict)
    return cast(dict[str, object], config)


@pytest.fixture(scope="module")
def compose_config_with_reranker() -> dict[str, object]:
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            ".env.example",
            "--profile",
            "api",
            "--profile",
            "reranker-evaluation",
            "config",
            "--format",
            "json",
        ],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    rendered = re.sub(
        r'("context": ")([^"]+)(")',
        lambda match: f"{match.group(1)}{match.group(2).replace('\\', '/')}{match.group(3)}",
        result.stdout,
    )
    config = json.loads(rendered)
    assert isinstance(config, dict)
    return cast(dict[str, object], config)


def _service(config: dict[str, object], name: str) -> dict[str, object]:
    services = config["services"]
    assert isinstance(services, dict)
    service = services[name]
    assert isinstance(service, dict)
    return service


def _network_names(service: dict[str, object]) -> set[str]:
    networks = service.get("networks", {})
    assert isinstance(networks, dict)
    return set(networks)


def _mapping(value: object) -> dict[str, object]:
    assert isinstance(value, dict)
    return cast(dict[str, object], value)


def test_compose_defines_a_single_separated_development_stack(
    compose_config: dict[str, object],
) -> None:
    services = _mapping(compose_config["services"])
    assert set(services) == {
        "api",
        "application-minio",
        "milvus",
        "milvus-etcd",
        "milvus-minio",
        "postgres",
        "redis",
    }

    networks = _mapping(compose_config["networks"])
    application_network = _mapping(networks["application-network"])
    milvus_network = _mapping(networks["milvus-internal"])
    milvus_host_network = _mapping(networks["milvus-host"])
    assert application_network.get("internal", False) is False
    assert milvus_network["internal"] is True
    assert milvus_host_network.get("internal", False) is False


def test_milvus_storage_is_isolated_from_business_object_storage(
    compose_config: dict[str, object],
) -> None:
    application_minio = _service(compose_config, "application-minio")
    milvus_minio = _service(compose_config, "milvus-minio")

    assert _network_names(application_minio) == {"application-network"}
    assert _network_names(milvus_minio) == {"milvus-internal"}
    assert application_minio["volumes"] != milvus_minio["volumes"]
    application_environment = _mapping(application_minio["environment"])
    milvus_environment = _mapping(milvus_minio["environment"])
    assert application_environment["MINIO_ROOT_USER"] != milvus_environment["MINIO_ROOT_USER"]


def test_milvus_uses_a_dedicated_host_exposure_network(
    compose_config: dict[str, object],
) -> None:
    milvus = _service(compose_config, "milvus")
    assert _network_names(milvus) == {"milvus-internal", "milvus-host"}
    assert milvus.get("ports")


def test_reranker_evaluation_runner_has_only_minimal_milvus_network(
    compose_config_with_reranker: dict[str, object],
) -> None:
    runner = _service(compose_config_with_reranker, "reranker-evaluation")
    assert _network_names(runner) == {"milvus-host"}
    assert "network_mode" not in runner
    environment = _mapping(runner["environment"])
    assert environment["MILVUS_URI"] == "http://milvus:19530"
    assert "DATABASE_URL" not in environment
    assert "REDIS_URL" not in environment
    assert "APPLICATION_S3_SECRET_ACCESS_KEY" not in environment
    assert "POSTGRES_PASSWORD" not in environment
    assert "MILVUS_ROOT_PASSWORD" not in environment
    assert runner["read_only"] is True
    assert runner["cap_drop"] == ["ALL"]
    assert runner["gpus"] == [{"count": -1}]


@pytest.mark.parametrize("service_name", ["milvus-etcd", "milvus-minio"])
def test_milvus_internal_dependencies_do_not_publish_host_ports(
    compose_config: dict[str, object], service_name: str
) -> None:
    service = _service(compose_config, service_name)
    assert service.get("ports", []) == []
    assert _network_names(service) == {"milvus-internal"}


def test_api_has_no_milvus_or_object_storage_root_credentials(
    compose_config: dict[str, object],
) -> None:
    api = _service(compose_config, "api")
    environment = _mapping(api["environment"])
    application_minio = _service(compose_config, "application-minio")
    minio_environment = _mapping(application_minio["environment"])
    assert "MILVUS_ROOT_PASSWORD" not in environment
    assert "MINIO_ROOT_PASSWORD" not in environment
    assert isinstance(environment["APPLICATION_S3_ACCESS_KEY_ID"], str)
    assert isinstance(environment["APPLICATION_S3_SECRET_ACCESS_KEY"], str)
    assert environment["APPLICATION_S3_ACCESS_KEY_ID"].strip()
    assert environment["APPLICATION_S3_SECRET_ACCESS_KEY"].strip()
    assert environment["APPLICATION_S3_ACCESS_KEY_ID"] != minio_environment["MINIO_ROOT_USER"]
    assert environment["APPLICATION_S3_SECRET_ACCESS_KEY"] != minio_environment["MINIO_ROOT_PASSWORD"]
    assert _network_names(api) == {"application-network"}


def test_all_published_ports_are_loopback_only(compose_config: dict[str, object]) -> None:
    services = compose_config["services"]
    assert isinstance(services, dict)
    for service in services.values():
        assert isinstance(service, dict)
        for port in service.get("ports", []):
            assert isinstance(port, dict)
            assert port["host_ip"] == "127.0.0.1"


def test_api_image_uses_the_exact_runtime_lock() -> None:
    dockerfile = (PROJECT_ROOT / "apps" / "api" / "Dockerfile").read_text(encoding="utf-8")
    lock = (PROJECT_ROOT / "apps" / "api" / "requirements.lock").read_text(encoding="utf-8")

    assert "requirements.lock" in dockerfile
    assert "pip install --requirement /tmp/requirements.lock" in dockerfile
    assert all("==" in line for line in lock.splitlines() if line and not line.startswith("#"))


def test_bootstrap_generates_every_runtime_secret_needed_by_compose() -> None:
    script = (PROJECT_ROOT / "infrastructure" / "scripts" / "bootstrap_dev.ps1").read_text(
        encoding="utf-8"
    )

    assert '"DATABASE_URL=postgresql+asyncpg://' in script
    assert '"CHECKPOINTER_SETUP_DATABASE_URL=postgresql://' in script
    assert '"CHECKPOINTER_WORKER_DATABASE_URL=postgresql://' in script
    assert '"CHECKPOINTER_WORKER_PASSWORD=$checkpointerWorkerPassword"' in script
    assert '"APPLICATION_S3_SECRET_ACCESS_KEY=$applicationS3Secret"' in script
    assert '"ATTACHMENT_PROCESSING_S3_SECRET_ACCESS_KEY=$attachmentProcessingS3Secret"' in script
    assert "function New-LocalHexSecret" in script
    assert '"JWT_SECRET=$jwtSecret"' in script
