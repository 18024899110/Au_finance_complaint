"""Explicit ownership scopes for authoritative knowledge records."""

from enum import StrEnum


class KnowledgeScopeKind(StrEnum):
    TENANT = "tenant"
    PLATFORM = "platform"
