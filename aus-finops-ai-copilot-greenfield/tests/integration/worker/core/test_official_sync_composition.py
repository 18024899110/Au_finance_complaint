from cryptography.fernet import Fernet

from apps.api.app.schemas.runtime_configuration import RuntimeReliabilityConfig
from apps.worker.worker.policy.composition import (
    OfficialSyncCompositionConfig,
    OfficialSyncCompositionDependencies,
    OfficialSyncSafetyConfig,
    configure_official_sync_worker,
)
from apps.worker.worker.policy.sync_runner import OfficialSyncRunner
from packages.ingestion.chunk_config import ChunkingConfig
from packages.ingestion.untrusted_content import UntrustedContentConfig
from packages.policy_sources.contracts import OfficialFetchLimits


class _Quarantine:
    pass


class _Resolver:
    pass


class _Requester:
    pass


class _SnapshotMetadata:
    pass


class _Tokenizer:
    identity = "test-tokenizer-v1"

    def count(self, text: str) -> int:
        return len(text.split())


def _config() -> OfficialSyncCompositionConfig:
    return OfficialSyncCompositionConfig(
        database_url="sqlite+aiosqlite:///:memory:",
        worker_id="official-sync-test-worker",
        etag_fernet_key=Fernet.generate_key().decode("ascii"),
        etag_key_ref="test-official-sync-key",
        runtime_reliability=RuntimeReliabilityConfig(
            outbox_batch_size=1,
            dispatcher_lease_seconds=2,
            run_lease_seconds=10,
            heartbeat_seconds=3,
            watchdog_scan_seconds=1,
            sse_poll_milliseconds=1,
            sse_keepalive_seconds=1,
            max_transient_retries=0,
            retry_backoff_base_seconds=1,
            retry_backoff_cap_seconds=1,
            max_message_bytes=1,
        ),
        fetch_limits=OfficialFetchLimits(
            maximum_bytes=1,
            connect_timeout_ms=1,
            total_timeout_ms=1,
            maximum_redirects=0,
        ),
        chunking=ChunkingConfig(
            tokenizer_identity="test-tokenizer-v1",
            parent_max_tokens=2,
            child_max_tokens=2,
            child_overlap_tokens=0,
            boundary_policy="test",
            version="test-chunks-v1",
            search_projection_config_version="test-search-v1",
        ),
        safety=OfficialSyncSafetyConfig(
            clamav_host="clamav",
            clamav_port=3310,
            clamav_timeout_seconds=1,
            sanitizer_base_url="http://document-sanitizer:8080",
            sanitizer_timeout_seconds=1,
            ocr_base_url="http://ocr:8080",
            ocr_timeout_seconds=1,
            preprocessing_config_version="test-preprocessing-v1",
            untrusted_content=UntrustedContentConfig(
                version="test-untrusted-v1", instruction_markers=("ignore previous instructions",)
            ),
        ),
    )


async def test_composition_accepts_only_explicit_worker_dependencies() -> None:
    import apps.worker.worker.policy.tasks as task_module

    runtime = configure_official_sync_worker(
        config=_config(),
        dependencies=OfficialSyncCompositionDependencies(
            quarantine=_Quarantine(),  # type: ignore[arg-type]
            dns_resolver=_Resolver(),  # type: ignore[arg-type]
            pinned_http_requester=_Requester(),  # type: ignore[arg-type]
            snapshot_metadata=_SnapshotMetadata(),  # type: ignore[arg-type]
            tokenizer=_Tokenizer(),
        ),
    )
    try:
        assert isinstance(runtime.runner, OfficialSyncRunner)
        assert task_module._runner is runtime.runner
    finally:
        await runtime.dispose()
