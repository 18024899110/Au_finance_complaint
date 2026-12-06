"""The first release must not contain an active delivery path."""

from __future__ import annotations

import pytest

from apps.api.app.providers.delivery.disabled import DeliveryNotConfigured, DisabledDeliveryProvider
from packages.schemas.drafts import DeliveryDestination


@pytest.mark.asyncio
async def test_disabled_delivery_provider_returns_a_typed_non_delivery_result() -> None:
    provider = DisabledDeliveryProvider()

    with pytest.raises(DeliveryNotConfigured, match="DELIVERY_NOT_CONFIGURED"):
        await provider.deliver(
            destination=DeliveryDestination(
                destination_type="complainant_email", opaque_destination_ref="destination-ref"
            ),
            artifact_id="artifact-ref",
        )
