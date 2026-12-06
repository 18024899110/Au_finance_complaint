"""Six typed Agent shells. They are graph nodes, never independent services."""

from packages.agents.case_qa import CaseQaAgent
from packages.agents.compliance import ComplianceAgent
from packages.agents.draft import DraftAgent

__all__ = ["CaseQaAgent", "ComplianceAgent", "DraftAgent"]
