from __future__ import annotations

import json
import re
import subprocess
from typing import cast

from tests.support.paths import repository_root

PROJECT_ROOT = repository_root(__file__)


def _runtime_compose_config() -> dict[str, object]:
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            ".env.example",
            "--profile",
            "runtime",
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
    return cast(dict[str, object], json.loads(rendered))


def _attachment_processing_compose_config() -> dict[str, object]:
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            ".env.example",
            "--profile",
            "attachment-processing",
            "--profile",
            "file-safety",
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
    return cast(dict[str, object], json.loads(rendered))


def test_runtime_processes_use_separate_queues_and_worker_image() -> None:
    config = _runtime_compose_config()
    services = cast(dict[str, dict[str, object]], config["services"])
    runtime_services = {
        "outbox-dispatcher",
        "run-watchdog",
        "agent-interactive-worker",
        "agent-background-worker",
    }

    assert runtime_services <= set(services)
    images = {str(services[name]["image"]) for name in runtime_services}
    assert len(images) == 1
    assert "agent_interactive" in str(services["agent-interactive-worker"]["command"])
    assert "agent_interactive" not in str(services["agent-background-worker"]["command"])


def test_runtime_workers_do_not_publish_ports_or_set_a_worker_count() -> None:
    config = _runtime_compose_config()
    services = cast(dict[str, dict[str, object]], config["services"])
    for name in (
        "outbox-dispatcher",
        "run-watchdog",
        "agent-interactive-worker",
        "agent-background-worker",
    ):
        service = services[name]
        assert service.get("ports", []) == []
        assert "--concurrency" not in str(service["command"])


def test_attachment_processing_worker_has_only_its_two_required_networks_and_no_host_port() -> None:
    config = _attachment_processing_compose_config()
    services = cast(dict[str, dict[str, object]], config["services"])
    worker = services["attachment-processing-worker"]
    environment = cast(dict[str, str], worker["environment"])

    assert worker.get("ports", []) == []
    assert set(cast(dict[str, object], worker["networks"])) == {
        "application-network",
        "document-processing",
    }
    assert worker["user"] == "10001:10001"
    assert worker["read_only"] is True
    assert "ALL" in worker["cap_drop"]
    assert "MILVUS_ROOT_PASSWORD" not in environment
    assert "MINIO_ROOT_PASSWORD" not in environment
    assert environment["ATTACHMENT_PROCESSING_S3_ACCESS_KEY_ID"] != environment.get(
        "APPLICATION_S3_ACCESS_KEY_ID"
    )
    assert "attachment-processing" in str(worker["command"])


def test_attachment_worker_policy_cannot_read_safe_or_write_quarantine_objects() -> None:
    policy = json.loads(
        (
            PROJECT_ROOT
            / "services"
            / "application-minio"
            / "policies"
            / "attachment-processing-worker-access.json"
        ).read_text(encoding="utf-8")
    )
    statements = cast(list[dict[str, object]], policy["Statement"])
    grants = {
        tuple(cast(list[str], statement["Action"])): tuple(cast(list[str], statement["Resource"]))
        for statement in statements
    }

    assert grants[("s3:GetObject",)] == ("arn:aws:s3:::case-attachments/quarantine/*",)
    assert grants[("s3:PutObject", "s3:PutObjectTagging")] == (
        "arn:aws:s3:::case-attachments/safe/*",
    )
