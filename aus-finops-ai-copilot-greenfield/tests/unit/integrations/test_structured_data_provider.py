from uuid import uuid4

import pytest
from pydantic import ValidationError

from apps.api.app.integrations.unavailable_structured_data import UnavailableStructuredDataProvider
from packages.integrations.structured_data import (
    StructuredDataReasonCode,
    StructuredDataRecord,
    StructuredDataRequest,
    StructuredDataResult,
    StructuredDataStatus,
)


@pytest.mark.asyncio
async def test_unavailable_provider_returns_typed_not_configured_without_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id = uuid4()

    def network_attempt(*_: object, **__: object) -> None:
        raise AssertionError("The unavailable provider must not open a network connection")

    monkeypatch.setattr("socket.create_connection", network_attempt)

    result = await UnavailableStructuredDataProvider().query(
        tenant_id=tenant_id,
        case_id=uuid4(),
        request=StructuredDataRequest(),
    )

    assert result.status is StructuredDataStatus.NOT_CONFIGURED
    assert result.reason_code is StructuredDataReasonCode.NOT_CONFIGURED
    assert result.records == ()


@pytest.mark.asyncio
async def test_unavailable_result_cannot_supply_records_for_evidence() -> None:
    tenant_id = uuid4()

    result = await UnavailableStructuredDataProvider().query(
        tenant_id=tenant_id,
        case_id=uuid4(),
        request=StructuredDataRequest(),
    )

    assert result.status is StructuredDataStatus.NOT_CONFIGURED
    assert not result.records
    assert not hasattr(result, "evidence_source")


def test_structured_data_result_rejects_empty_success_and_not_configured_records() -> None:
    with pytest.raises(ValidationError, match="AVAILABLE requires records"):
        StructuredDataResult(status=StructuredDataStatus.AVAILABLE)

    with pytest.raises(ValidationError, match="NOT_CONFIGURED cannot return records"):
        StructuredDataResult(
            status=StructuredDataStatus.NOT_CONFIGURED,
            reason_code=StructuredDataReasonCode.NOT_CONFIGURED,
            records=(
                StructuredDataRecord(
                    source_system="test",
                    provider_record_id="record-1",
                    fields={"status": "invented"},
                ),
            ),
        )
