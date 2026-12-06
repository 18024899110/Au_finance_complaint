from __future__ import annotations

import json
import re
import subprocess
from typing import cast

from tests.support.paths import repository_root

PROJECT_ROOT = repository_root(__file__)


def test_milvus_worker_isolated_profile_has_only_required_networks() -> None:
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            ".env.example",
            "--profile",
            "milvus-worker",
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
        lambda match: f"{match.group(1)}{match.group(2).replace(chr(92), '/')}{match.group(3)}",
        result.stdout,
    )
    config = cast(dict[str, object], json.loads(rendered))
    services = cast(dict[str, dict[str, object]], config["services"])
    worker = services["milvus-worker"]
    assert worker.get("ports", []) == []
    assert set(cast(dict[str, object], worker["networks"])) == {
        "application-network",
        "milvus-internal",
    }
    assert "document-processing" not in cast(dict[str, object], worker["networks"])
    environment = cast(dict[str, str], worker["environment"])
    assert "MILVUS_WORKER_TOKEN" in environment
    assert "MILVUS_ROOT_PASSWORD" not in environment
    assert "MINIO_ROOT_PASSWORD" not in environment
