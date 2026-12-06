"""Validated, versioned inputs for the reliable runtime."""

from collections.abc import Mapping

from pydantic import (
    BaseModel,
    ConfigDict,
    NonNegativeInt,
    PositiveInt,
    ValidationError,
    model_validator,
)


class RuntimeReliabilityNotConfigured(RuntimeError):
    """The Worker must not start until an approved configuration is active."""


class RuntimeReliabilityConfig(BaseModel):
    """Reliability values selected by the registered development experiment.

    This model deliberately has no defaults. A process receives values only from the active,
    versioned ``runtime.reliability`` configuration after an approval decision.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    outbox_batch_size: PositiveInt
    dispatcher_lease_seconds: PositiveInt
    run_lease_seconds: PositiveInt
    heartbeat_seconds: PositiveInt
    watchdog_scan_seconds: PositiveInt
    sse_poll_milliseconds: PositiveInt
    sse_keepalive_seconds: PositiveInt
    max_transient_retries: NonNegativeInt
    retry_backoff_base_seconds: PositiveInt
    retry_backoff_cap_seconds: PositiveInt
    max_message_bytes: PositiveInt

    @model_validator(mode="after")
    def validate_timing_relationships(self) -> "RuntimeReliabilityConfig":
        if self.heartbeat_seconds * 3 >= self.run_lease_seconds:
            raise ValueError("heartbeat_seconds must be less than one third of run_lease_seconds")
        if self.retry_backoff_cap_seconds < self.retry_backoff_base_seconds:
            raise ValueError("retry_backoff_cap_seconds must be at least retry_backoff_base_seconds")
        return self


def validate_runtime_reliability(
    payload: Mapping[str, object] | None,
    *,
    measured_dispatch_send_timeout_milliseconds: int,
) -> RuntimeReliabilityConfig:
    """Validate a persisted configuration against its calibration measurement."""
    if payload is None:
        raise RuntimeReliabilityNotConfigured("No active configuration exists for runtime.reliability")
    if measured_dispatch_send_timeout_milliseconds <= 0:
        raise ValueError("measured dispatch send timeout must be positive")
    config = RuntimeReliabilityConfig.model_validate(payload)
    if config.dispatcher_lease_seconds * 1000 <= measured_dispatch_send_timeout_milliseconds:
        raise ValidationError.from_exception_data(
            RuntimeReliabilityConfig.__name__,
            [
                {
                    "type": "value_error",
                    "loc": ("dispatcher_lease_seconds",),
                    "input": config.dispatcher_lease_seconds,
                    "ctx": {
                        "error": ValueError(
                            "dispatcher lease must exceed the measured dispatch send timeout"
                        )
                    },
                }
            ],
        )
    return config
