"""SSE projections over durable, authorised PostgreSQL Run events."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID

from apps.api.app.models.conversation import AgentRunStatus
from apps.api.app.repositories.run_event_repository import RunEventRepository
from apps.api.app.schemas.run_events import RunEventType
from apps.api.app.security.authorization import AuthorizationService, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import AuthorizedActor, ResourceType

_TERMINAL_EVENT_TYPES = frozenset(
    {
        RunEventType.RUN_CANCELLED,
        RunEventType.RUN_COMPLETED,
        RunEventType.RUN_FAILED,
    }
)

_TERMINAL_RUN_STATUSES = frozenset(
    {
        AgentRunStatus.COMPLETED,
        AgentRunStatus.FAILED,
        AgentRunStatus.CANCELLED,
        AgentRunStatus.RESOURCE_LIMIT_REACHED,
    }
)


@dataclass(frozen=True, slots=True)
class ServerSentEvent:
    event_id: int
    event_type: RunEventType
    data_json: str

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ServerSentEvent 所属的业务约束。
    # 3. 输出：返回签名约定的 bytes；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def encode(self) -> bytes:
        return (
            f"id: {self.event_id}\n"
            f"event: {self.event_type.value}\n"
            f"data: {self.data_json}\n\n"
        ).encode()


class SseService:
    """Reads one authorised durable event page.

    Poll cadence and keepalive duration require a future approved reliability configuration.  This
    service therefore never creates an implicit polling loop; FastAPI's streaming adapter may call
    it repeatedly only after that configuration is activated.
    """

    # 1. 输入：调用方传入的 self、repository、authorization、page_size。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SseService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(
        self, repository: RunEventRepository, authorization: AuthorizationService, *, page_size: int
    ) -> None:
        if page_size <= 0:
            raise ValueError("page_size must be positive")
        self._repository = repository
        self._authorization = authorization
        self._page_size = page_size

    # 1. 输入：调用方传入的 self、actor、run_id、after。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SseService 所属的业务约束。
    # 3. 输出：返回签名约定的 AsyncIterator[ServerSentEvent]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def stream(
        self, *, actor: AuthorizedActor, run_id: UUID, after: int
    ) -> AsyncIterator[ServerSentEvent]:
        if after < 0:
            raise ValueError("SSE cursor cannot be negative")
        run = await self._repository.get_run_for_tenant(tenant_id=actor.tenant_id, run_id=run_id)
        if run is None:
            return
        await self._authorization.require(
            actor, Permission.CASE_READ, ResourceRef(ResourceType.CASE, run.case_id)
        )
        events = await self._repository.read_after(
            tenant_id=actor.tenant_id, run_id=run_id, after=after, limit=self._page_size
        )
        for event in events:
            event_type = RunEventType(event.event_type)
            yield ServerSentEvent(
                event_id=event.event_id,
                event_type=event_type,
                data_json=json.dumps(event.payload, separators=(",", ":"), sort_keys=True),
            )
            if event_type in _TERMINAL_EVENT_TYPES:
                return
        if run.status in _TERMINAL_RUN_STATUSES:
            return
