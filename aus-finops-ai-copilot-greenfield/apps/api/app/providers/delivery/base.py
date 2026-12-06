"""Delivery extension point. No live implementation is registered in version one."""

from typing import Protocol
from uuid import UUID

from packages.schemas.drafts import DeliveryDestination, DeliveryReceipt


class DeliveryProvider(Protocol):
    async def deliver(
        self, *, destination: DeliveryDestination, artifact_id: UUID | str
    ) -> DeliveryReceipt: ...
