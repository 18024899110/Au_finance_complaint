from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    event,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base


def _now() -> datetime:
    return datetime.now().astimezone()


def _uuid_column(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), primary_key=primary_key, default=uuid4)


class MembershipStatus(StrEnum):
    ACTIVE = "active"
    REVOKED = "revoked"


class GrantStatus(StrEnum):
    ACTIVE = "active"
    REVOKED = "revoked"


class ApprovalPurpose(StrEnum):
    ATTACHMENT_QUARANTINE_RELEASE = "attachment_quarantine_release"
    HIGH_RISK_ACCESS_CHANGE = "high_risk_access_change"
    KILL_SWITCH_RESTORE = "kill_switch_restore"
    SECURITY_FEATURE_ENABLE = "security_feature_enable"
    OFFICIAL_SOURCE_ALLOWLIST = "official_source_allowlist"
    OFFICIAL_AUTHORITY_SCOPE = "official_authority_scope"
    EXPERIENCE_FEATURE_ENABLE = "experience_feature_enable"


class ApprovalRequestStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class Decision(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class KillSwitchScope(StrEnum):
    GLOBAL = "global"
    TENANT = "tenant"
    FEATURE = "feature"


class KillSwitchStatus(StrEnum):
    DISENGAGED = "disengaged"
    ENGAGED = "engaged"
    RESTORE_PENDING = "restore_pending"


class Tenant(Base):
    __tablename__ = "tenants"

    tenant_id: Mapped[UUID] = _uuid_column(primary_key=True)
    status: Mapped[str] = mapped_column(String(32), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (Index("uq_users_normalized_email", "normalized_email", unique=True),)

    user_id: Mapped[UUID] = _uuid_column(primary_key=True)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False, default="Authorized operator")
    normalized_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class UserCredential(Base):
    __tablename__ = "user_credentials"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.user_id"), primary_key=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    failed_login_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    credential_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    password_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    __table_args__ = (
        Index("ix_auth_sessions_token_hash", "token_hash", unique=True),
        Index("ix_auth_sessions_user_active", "user_id", "revoked_at", "expires_at"),
    )

    session_id: Mapped[UUID] = _uuid_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.user_id"), nullable=False)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class TenantInvitation(Base):
    __tablename__ = "tenant_invitations"
    __table_args__ = (
        Index("ix_tenant_invitations_lookup", "tenant_id", "status", "expires_at"),
        Index("uq_tenant_invitation_fingerprint", "code_fingerprint", unique=True),
    )

    invitation_id: Mapped[UUID] = _uuid_column(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=False)
    code_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    code_verifier: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    max_uses: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    used_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[UUID] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RoleApplication(Base):
    __tablename__ = "role_applications"
    __table_args__ = (
        Index("ix_role_applications_tenant_status", "tenant_id", "status"),
        Index(
            "uq_role_application_pending",
            "membership_id",
            "requested_roles_hash",
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
    )

    application_id: Mapped[UUID] = _uuid_column(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=False)
    membership_id: Mapped[UUID] = mapped_column(ForeignKey("tenant_memberships.membership_id"), nullable=False)
    requested_roles: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    requested_roles_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    proposed_by: Mapped[UUID] = mapped_column(nullable=False)
    membership_version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TenantMembership(Base):
    __tablename__ = "tenant_memberships"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="uq_tenant_membership"),
        Index("ix_tenant_memberships_tenant_user", "tenant_id", "user_id"),
    )

    membership_id: Mapped[UUID] = _uuid_column(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=False)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.user_id"), nullable=False)
    status: Mapped[MembershipStatus] = mapped_column(String(32), default=MembershipStatus.ACTIVE)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class MembershipRoleAssignment(Base):
    __tablename__ = "membership_role_assignments"
    __table_args__ = (UniqueConstraint("membership_id", "role", name="uq_membership_role"),)

    assignment_id: Mapped[UUID] = _uuid_column(primary_key=True)
    membership_id: Mapped[UUID] = mapped_column(ForeignKey("tenant_memberships.membership_id"))
    role: Mapped[str] = mapped_column(String(64))
    status: Mapped[GrantStatus] = mapped_column(String(32), default=GrantStatus.ACTIVE)
    granted_by: Mapped[UUID | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class PermissionGrant(Base):
    __tablename__ = "permission_grants"
    __table_args__ = (
        UniqueConstraint("membership_id", "permission", name="uq_membership_permission"),
    )

    grant_id: Mapped[UUID] = _uuid_column(primary_key=True)
    membership_id: Mapped[UUID] = mapped_column(ForeignKey("tenant_memberships.membership_id"))
    permission: Mapped[str] = mapped_column(String(128))
    status: Mapped[GrantStatus] = mapped_column(String(32), default=GrantStatus.ACTIVE)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    granted_by: Mapped[UUID | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ResourcePermissionGrant(Base):
    __tablename__ = "resource_permission_grants"
    __table_args__ = (
        UniqueConstraint(
            "membership_id",
            "resource_type",
            "resource_id",
            "permission",
            name="uq_resource_permission",
        ),
        Index("ix_resource_permission_membership", "membership_id", "resource_type", "permission"),
    )

    grant_id: Mapped[UUID] = _uuid_column(primary_key=True)
    membership_id: Mapped[UUID] = mapped_column(ForeignKey("tenant_memberships.membership_id"))
    resource_type: Mapped[str] = mapped_column(String(32))
    resource_id: Mapped[UUID] = mapped_column(nullable=False)
    permission: Mapped[str] = mapped_column(String(128))
    status: Mapped[GrantStatus] = mapped_column(String(32), default=GrantStatus.ACTIVE)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    granted_by: Mapped[UUID | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ReviewerAvailabilityState(Base):
    """Current, CAS-protected opt-in state used only for review-task assignment."""

    __tablename__ = "reviewer_availability_states"
    __table_args__ = (UniqueConstraint("tenant_id", "membership_id", name="uq_reviewer_availability"),)

    membership_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenant_memberships.membership_id"), primary_key=True
    )
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=False)
    available_for_assignment: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    __table_args__ = (Index("ix_approval_requests_tenant_status", "tenant_id", "status"),)

    request_id: Mapped[UUID] = _uuid_column(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"))
    purpose: Mapped[str] = mapped_column(String(64))
    target_type: Mapped[str] = mapped_column(String(64))
    target_id: Mapped[UUID] = mapped_column(nullable=False)
    target_version: Mapped[int] = mapped_column(Integer)
    target_hash: Mapped[str] = mapped_column(String(128))
    proposed_by: Mapped[UUID] = mapped_column(nullable=False)
    status: Mapped[ApprovalRequestStatus] = mapped_column(
        String(32), default=ApprovalRequestStatus.PENDING
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class ApprovalDecision(Base):
    __tablename__ = "approval_decisions"
    __table_args__ = (
        UniqueConstraint("request_id", "actor_id", name="uq_approval_decision_actor"),
    )

    decision_id: Mapped[UUID] = _uuid_column(primary_key=True)
    request_id: Mapped[UUID] = mapped_column(ForeignKey("approval_requests.request_id"))
    actor_id: Mapped[UUID] = mapped_column(nullable=False)
    decision: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(Text)
    actor_roles: Mapped[list[str]] = mapped_column(JSON, default=list)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ConfigurationVersion(Base):
    __tablename__ = "configuration_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "key", "version", name="uq_config_version"),
        Index(
            "uq_global_config_version",
            "key",
            "version",
            unique=True,
            postgresql_where=text("tenant_id IS NULL"),
            sqlite_where=text("tenant_id IS NULL"),
        ),
    )

    configuration_version_id: Mapped[UUID] = _uuid_column(primary_key=True)
    tenant_id: Mapped[UUID | None] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=True)
    key: Mapped[str] = mapped_column(String(128))
    version: Mapped[int] = mapped_column(Integer)
    schema_version: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict[str, object]] = mapped_column(JSON)
    payload_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="created")
    created_by: Mapped[UUID] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ActiveConfiguration(Base):
    __tablename__ = "active_configurations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "key", name="uq_active_configuration"),
        Index(
            "uq_global_active_configuration",
            "key",
            unique=True,
            postgresql_where=text("tenant_id IS NULL"),
            sqlite_where=text("tenant_id IS NULL"),
        ),
    )

    active_configuration_id: Mapped[UUID] = _uuid_column(primary_key=True)
    tenant_id: Mapped[UUID | None] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=True)
    key: Mapped[str] = mapped_column(String(128))
    configuration_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("configuration_versions.configuration_version_id")
    )
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class KillSwitchState(Base):
    __tablename__ = "kill_switch_states"
    __table_args__ = (
        UniqueConstraint("tenant_id", "scope", "feature_key", name="uq_kill_switch_target"),
    )

    kill_switch_id: Mapped[UUID] = _uuid_column(primary_key=True)
    tenant_id: Mapped[UUID | None] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=True)
    scope: Mapped[str] = mapped_column(String(32))
    feature_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    state: Mapped[KillSwitchStatus] = mapped_column(String(32), default=KillSwitchStatus.DISENGAGED)
    version: Mapped[int] = mapped_column(Integer, default=1)
    engaged_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    engaged_by: Mapped[UUID | None] = mapped_column(nullable=True)
    restore_request_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("approval_requests.request_id")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class KillSwitchEvent(Base):
    __tablename__ = "kill_switch_events"

    event_id: Mapped[UUID] = _uuid_column(primary_key=True)
    kill_switch_id: Mapped[UUID] = mapped_column(ForeignKey("kill_switch_states.kill_switch_id"))
    from_state: Mapped[str] = mapped_column(String(32))
    to_state: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(Text)
    actor_id: Mapped[UUID] = mapped_column(nullable=False)
    approval_request_id: Mapped[UUID | None] = mapped_column(nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_tenant_created", "tenant_id", "created_at"),)

    audit_id: Mapped[UUID] = _uuid_column(primary_key=True)
    tenant_id: Mapped[UUID | None] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=True)
    actor_id: Mapped[UUID | None] = mapped_column(nullable=True)
    actor_type: Mapped[str] = mapped_column(String(32))
    actor_membership_id: Mapped[UUID | None] = mapped_column(nullable=True)
    actor_roles: Mapped[list[str]] = mapped_column(JSON, default=list)
    action: Mapped[str] = mapped_column(String(128))
    object_type: Mapped[str] = mapped_column(String(64))
    object_id: Mapped[str] = mapped_column(String(128))
    data_classification: Mapped[str] = mapped_column(String(32), default="operational")
    before_summary: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    after_summary: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    metadata_json: Mapped[dict[str, object]] = mapped_column("metadata", JSON, default=dict)
    request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    event_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


def _reject_audit_mutation(*_: object) -> None:
    raise ValueError("Audit logs are append-only")


event.listen(AuditLog, "before_update", _reject_audit_mutation)
event.listen(AuditLog, "before_delete", _reject_audit_mutation)
