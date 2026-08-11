"""
ORM models — import all models here so Alembic can detect schema changes.
"""

from app.models.audit import AuditLog  # noqa: F401
from app.models.case import Case, CaseEvent  # noqa: F401
from app.models.chunk import Chunk  # noqa: F401
from app.models.citation import Citation  # noqa: F401
from app.models.configuration import ActiveConfiguration, ConfigurationVersion  # noqa: F401
from app.models.conversation import (  # noqa: F401
    Conversation,
    ConversationMessage,
    ConversationSummary,
    ConversationTurn,
)
from app.models.document import CaseAttachment, Document, DocumentVersion  # noqa: F401
from app.models.retrieval import RetrievalLog  # noqa: F401
from app.models.review import ReviewTask  # noqa: F401
from app.models.runtime import AgentRun, OutboxEvent, RunEvent, RunOperation, RuntimeInterrupt  # noqa: F401
from app.models.security import (  # noqa: F401
    AccessChangeProposal,
    ApprovalDecision,
    ApprovalRequest,
    KillSwitchEvent,
    KillSwitchState,
    MembershipRoleAssignment,
    MigrationRun,
    PermissionGrant,
    ResourcePermissionGrant,
    ReviewerAvailability,
    TenantMembership,
)
from app.models.tenant import Tenant  # noqa: F401
from app.models.user import User, UserRole  # noqa: F401
from app.models.workflow import WorkflowRun, WorkflowStep  # noqa: F401
