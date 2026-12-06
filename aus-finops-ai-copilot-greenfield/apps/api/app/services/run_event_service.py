"""Append and project safe business events in the caller's transaction."""

from __future__ import annotations

from apps.api.app.models.conversation import AgentRun
from apps.api.app.models.runtime import RunEvent
from apps.api.app.repositories.run_event_repository import RunEventRepository
from apps.api.app.schemas.run_events import RunEventInput


class RunEventService:
    # 1. 输入：调用方传入的 self、repository。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunEventService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, repository: RunEventRepository) -> None:
        self._repository = repository

    # 1. 输入：调用方传入的 self、run、event_key、event。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunEventService 所属的业务约束。
    # 3. 输出：返回签名约定的 RunEvent；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def append(
        self, *, run: AgentRun, event_key: str, event: RunEventInput
    ) -> RunEvent:
        """Append one event or return the prior event for an idempotent replay.

        Callers generate event keys from a stable Run state version.  This method deliberately does
        not commit: status transition, audit and event must succeed or roll back together.
        """
        existing = await self._repository.get_by_key(event_key=event_key)
        if existing is not None:
            return existing
        payload = event.validated_payload().model_dump(mode="json")
        record = RunEvent(
            tenant_id=run.tenant_id,
            case_id=run.case_id,
            conversation_id=run.conversation_id,
            turn_id=run.turn_id,
            run_id=run.run_id,
            event_key=event_key,
            event_type=event.event_type.value,
            visibility=event.visibility,
            payload=payload,
        )
        self._repository._session.add(record)
        await self._repository._session.flush()
        return record
