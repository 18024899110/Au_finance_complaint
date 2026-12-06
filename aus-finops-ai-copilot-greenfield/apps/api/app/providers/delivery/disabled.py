"""Fail closed instead of silently simulating delivery."""

from uuid import UUID

from apps.api.app.providers.delivery.base import DeliveryProvider
from packages.schemas.drafts import DeliveryDestination, DeliveryReceipt


class DeliveryNotConfigured(RuntimeError):
    code = "DELIVERY_NOT_CONFIGURED"

    def __init__(self) -> None:
        super().__init__(self.code)


class DisabledDeliveryProvider(DeliveryProvider):
    async def deliver(
        self, *, destination: DeliveryDestination, artifact_id: UUID | str
    ) -> DeliveryReceipt:
        del destination, artifact_id
        raise DeliveryNotConfigured()
