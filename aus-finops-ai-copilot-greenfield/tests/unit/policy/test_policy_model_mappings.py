from sqlalchemy import inspect

from apps.api.app.models.policy import TenantPolicy, TenantPolicyVersion


def test_tenant_policy_mapping_has_identity_lifecycle_and_version_references() -> None:
    columns = TenantPolicy.__table__.c

    assert {
        "policy_id",
        "tenant_id",
        "title",
        "product_area",
        "jurisdiction",
        "lifecycle_status",
        "current_policy_version_id",
        "pending_policy_version_id",
        "created_by",
        "version",
        "created_at",
        "updated_at",
    } == set(columns.keys())
    assert columns.policy_id.primary_key is True
    assert columns.current_policy_version_id.nullable is True
    assert columns.pending_policy_version_id.nullable is True


def test_tenant_policy_version_mapping_is_reference_only_and_has_no_body() -> None:
    columns = TenantPolicyVersion.__table__.c

    assert {
        "policy_version_id",
        "tenant_id",
        "policy_id",
        "source_id",
        "source_version_id",
        "version_number",
        "effective_from",
        "effective_to",
        "approval_status",
        "activation_status",
        "approval_request_id",
        "source_manifest_ref",
        "processing_config_version",
        "chunk_config_version",
        "supersedes_policy_version_id",
        "content_hash",
        "created_at",
    } == set(columns.keys())
    assert {"canonical_text", "search_text", "raw_storage_ref", "query_text"}.isdisjoint(columns)
    assert list(inspect(TenantPolicyVersion).relationships) == []
