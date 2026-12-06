from sqlalchemy import inspect

from apps.api.app.models.official_source import (
    OfficialSnapshot,
    OfficialSnapshotDiff,
    OfficialSourceAllowlist,
    OfficialSourceAllowlistVersion,
    OfficialSourceConditionalValidator,
    OfficialSourceSyncAttempt,
    OfficialSourceSyncJob,
    OfficialSyncReceipt,
)


def test_official_source_identity_is_metadata_only() -> None:
    columns = OfficialSourceAllowlist.__table__.c

    assert {
        "source_id",
        "authority",
        "jurisdiction",
        "lifecycle_status",
        "current_allowlist_version_id",
        "pending_allowlist_version_id",
        "current_snapshot_id",
        "pending_snapshot_id",
        "version",
        "created_at",
        "updated_at",
    } == set(columns.keys())
    assert {"https_origin", "response_body", "canonical_text", "raw_storage_ref"}.isdisjoint(columns)


def test_official_source_version_and_sync_mappings_hold_governance_metadata() -> None:
    version_columns = OfficialSourceAllowlistVersion.__table__.c
    job_columns = OfficialSourceSyncJob.__table__.c
    attempt_columns = OfficialSourceSyncAttempt.__table__.c
    receipt_columns = OfficialSyncReceipt.__table__.c
    validator_columns = OfficialSourceConditionalValidator.__table__.c

    assert {
        "https_origin",
        "allowed_path_prefixes",
        "entrypoint_url",
        "redirect_policy",
        "expected_content_types",
        "sync_schedule_ref",
        "proposal_request_id",
        "approval_request_id",
        "previous_allowlist_version_id",
        "configuration_hash",
        "version_number",
    }.issubset(version_columns.keys())
    assert {"cancel_requested", "lease_token", "heartbeat_at", "attempts", "error_code"}.issubset(
        job_columns.keys()
    )
    assert {"attempt_number", "worker_id", "outcome", "metadata"}.issubset(attempt_columns.keys())
    assert {
        "source_config_version",
        "requested_at",
        "final_canonical_url",
        "response_metadata",
        "content_hash",
        "result_kind",
        "safety_manifest_ref",
    }.issubset(receipt_columns.keys())
    assert {"response_body", "raw_response", "query_text"}.isdisjoint(receipt_columns.keys())
    assert {
        "source_id",
        "source_config_version",
        "etag_ciphertext",
        "etag_key_ref",
        "etag_fingerprint",
        "last_modified",
        "version",
    }.issubset(validator_columns.keys())
    assert {"etag", "raw_etag", "response_body"}.isdisjoint(validator_columns.keys())


def test_active_sync_job_and_receipt_idempotency_constraints_are_declared() -> None:
    job_indexes = {index.name: index for index in OfficialSourceSyncJob.__table__.indexes}
    receipt_constraints = {
        constraint.name: constraint for constraint in OfficialSyncReceipt.__table__.constraints
    }

    assert "uq_official_sync_active_source_config" in job_indexes
    predicate = str(
        job_indexes["uq_official_sync_active_source_config"].dialect_options["postgresql"]["where"]
    )
    assert "cancel_requested" not in predicate
    assert "uq_official_sync_receipt_attempt" in receipt_constraints


def test_official_snapshot_and_diff_mappings_do_not_store_source_bodies() -> None:
    snapshot_columns = OfficialSnapshot.__table__.c
    diff_columns = OfficialSnapshotDiff.__table__.c

    assert {
        "source_version_id",
        "snapshot_version",
        "effective_from",
        "effective_to",
        "sanitized_object_ref",
        "diff_id",
        "approval_status",
        "activation_status",
        "supersedes_snapshot_id",
        "content_hash",
    }.issubset(snapshot_columns.keys())
    assert {
        "old_snapshot_id",
        "new_snapshot_id",
        "structural_change_summary",
        "content_hash",
        "safety_findings",
        "review_classification",
    }.issubset(diff_columns.keys())
    assert {"canonical_text", "search_text", "response_body", "executable_markup"}.isdisjoint(
        set(snapshot_columns) | set(diff_columns)
    )
    assert list(inspect(OfficialSnapshot).relationships) == []
