"""Stable identity and resource types used at security boundaries."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID


class ActorType(StrEnum):
    HUMAN = "human"
    SERVICE_ACCOUNT = "service_account"
    AGENT = "agent"
    SYSTEM = "system"


class HumanRole(StrEnum):
    CASE_HANDLER = "case_handler"
    COMPLIANCE_REVIEWER = "compliance_reviewer"
    KNOWLEDGE_MANAGER = "knowledge_manager"
    SYSTEM_ADMINISTRATOR = "system_administrator"
    AUDIT_RISK_READER = "audit_risk_reader"


class ResourceType(StrEnum):
    CASE = "case"
    POLICY = "policy"
    EXPERIENCE = "experience"
    TENANT = "tenant"


@dataclass(frozen=True, slots=True)
class AuthorizedActor:
    """Server-resolved identity and grants without business content or secrets."""

    actor_id: UUID
    actor_type: ActorType
    user_id: UUID | None
    tenant_id: UUID
    membership_id: UUID | None
    roles: frozenset[HumanRole]
    direct_permissions: frozenset[str]
    correlation_id: str
