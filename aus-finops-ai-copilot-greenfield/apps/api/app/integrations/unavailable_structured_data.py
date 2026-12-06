"""Default development adapter for an intentionally unavailable business system."""
from __future__ import annotations

from uuid import UUID

from packages.integrations.structured_data import (
    StructuredDataProvider,
    StructuredDataReasonCode,
    StructuredDataRequest,
    StructuredDataResult,
    StructuredDataStatus,
)


class UnavailableStructuredDataProvider(StructuredDataProvider):
    """Returns an explicit boundary result without contacting any external system."""

    async def query(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        request: StructuredDataRequest,
    ) -> StructuredDataResult:
        return StructuredDataResult(
            status=StructuredDataStatus.NOT_CONFIGURED,
            reason_code=StructuredDataReasonCode.NOT_CONFIGURED,
        )
