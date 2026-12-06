from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.attachment import CaseAttachment
from apps.api.app.models.conversation import AgentRun
from tests.contracts.api.test_conversation_runtime_routes import auth_headers, create_case_run


@pytest.mark.asyncio
async def test_run_entrypoints_return_the_shared_attachment_blockers(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    tenant_id, user_id, case_id, run_id = await create_case_run(session)
    session.add(
        CaseAttachment(
            tenant_id=tenant_id,
            case_id=case_id,
            source_id=uuid4(),
            processing_status="indexing",
            client_request_id=uuid4().hex,
        )
    )
    await session.commit()
    conversation_id = await session.scalar(
        select(AgentRun.conversation_id).where(AgentRun.run_id == run_id)
    )
    assert conversation_id is not None
    headers = {
        **auth_headers(user_id=user_id, tenant_id=tenant_id),
        "Idempotency-Key": str(uuid4()),
    }

    start = await client.post(
        f"/api/v1/cases/{case_id}/conversation/start",
        headers=headers,
        json={"message": "Do not create a run."},
    )
    turn = await client.post(
        f"/api/v1/conversations/{conversation_id}/turns",
        headers=headers,
        json={"message": "Do not create a turn.", "turn_type": "case_question"},
    )

    expected = {
        "code": "attachment_preconditions_failed",
        "blockers": [
            {
                "code": "attachment_processing",
                "attachment_id": start.json()["blockers"][0]["attachment_id"],
                "processing_status": "indexing",
            }
        ],
    }
    assert start.status_code == 409
    assert start.json() == expected
    assert turn.status_code == 409
    assert turn.json() == expected
