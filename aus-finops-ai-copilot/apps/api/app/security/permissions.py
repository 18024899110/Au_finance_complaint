"""Closed permission vocabulary for deterministic authorization checks."""

from enum import StrEnum


class Permission(StrEnum):
    CASE_CREATE = "case.create"
    CASE_READ = "case.read"
    CASE_UPDATE = "case.update"
    CASE_RUN = "case.run"
    CASE_ASSIGN = "case.assign"
    CASE_REASSIGN = "case.reassign"
    CASE_ESCALATE = "case.escalate"
    ATTACHMENT_UPLOAD = "attachment.upload"
    ATTACHMENT_READ = "attachment.read"
    REVIEW_READ = "review.read"
    REVIEW_SUBMIT = "review.submit"
    POLICY_UPLOAD = "policy.upload"
    POLICY_READ = "policy.read"
    POLICY_APPROVE = "policy.approve"
    AUDIT_READ_OPERATIONAL = "audit.read_operational"
    AUDIT_READ_CASE = "audit.read_case"
    OPERATIONS_METRICS_READ = "operations.metrics.read"
    TENANT_CONFIG_READ = "tenant.config.read"
    TENANT_CONFIG_MANAGE = "tenant.config.manage"
    TENANT_IDENTITY_READ = "tenant.identity.read"
    TENANT_IDENTITY_MANAGE = "tenant.identity.manage"
    TENANT_KILL_SWITCH_ENGAGE = "tenant.kill_switch.engage"
    TENANT_KILL_SWITCH_RESTORE = "tenant.kill_switch.restore"
    PLATFORM_KILL_SWITCH_ENGAGE = "platform.kill_switch.engage"
    PLATFORM_KILL_SWITCH_RESTORE = "platform.kill_switch.restore"
    RECORDS_LEGAL_HOLD_ISSUE = "records.legal_hold.issue"
    RECORDS_LEGAL_HOLD_RELEASE = "records.legal_hold.release"


ALL_PERMISSIONS = frozenset(Permission)
