from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.security import AuditLog
from apps.api.app.security.audit_redaction import JsonValue, redact_audit_value
from apps.api.app.security.types import AuthorizedActor


@dataclass(frozen=True, slots=True)
class AuditEvent:
    tenant_id: UUID | None
    actor: AuthorizedActor
    action: str
    object_type: str
    object_id: str
    data_classification: str
    before_summary: dict[str, JsonValue] | None
    after_summary: dict[str, JsonValue] | None
    metadata: dict[str, JsonValue]
    request_id: str | None = None


class AuditService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AuditService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、event。
    # 2. 逻辑：写入审计或领域事件记录，并遵守 AuditService 所属的业务约束。
    # 3. 输出：返回签名约定的 AuditLog；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def record(self, event: AuditEvent) -> AuditLog:
        record = AuditLog(
            tenant_id=event.tenant_id,
            actor_id=event.actor.actor_id,
            actor_type=event.actor.actor_type.value,
            actor_membership_id=event.actor.membership_id,
            actor_roles=sorted(role.value for role in event.actor.roles),
            action=event.action,
            object_type=event.object_type,
            object_id=event.object_id,
            data_classification=event.data_classification,
            before_summary=redact_audit_value(event.before_summary)
            if event.before_summary
            else None,
            after_summary=redact_audit_value(event.after_summary) if event.after_summary else None,
            metadata_json=redact_audit_value(event.metadata),
            request_id=event.request_id,
        )
        self._session.add(record)
        await self._session.flush()
        return record
