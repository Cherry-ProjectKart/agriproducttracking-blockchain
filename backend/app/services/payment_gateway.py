"""Simulated payment gateway (BPT-113).

The payment service calls a gateway through the PaymentGateway interface. SimulatedPaymentGateway
only creates a local reference. It makes no network call, uses no credentials and moves no money.

A future project could replace it with a real provider by implementing the same interface. No such
provider is part of this project. Tests inject a gateway that fails, to check the failure path.
"""

import secrets
from dataclasses import dataclass
from typing import Protocol


class PaymentGatewayError(Exception):
    """Raised by a gateway when a charge is declined or cannot be completed. The attempt is recorded as FAILED."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class GatewayResult:
    """A successful simulated charge. simulated_reference is a local identifier, not a bank or provider reference."""

    simulated_reference: str


class PaymentGateway(Protocol):
    def charge(self, *, amount_paise: int, currency: str, attempt_key: str) -> GatewayResult:
        """Attempt a simulated charge. Returns GatewayResult or raises PaymentGatewayError."""
        ...


class SimulatedPaymentGateway:
    """Local mock. Creates a unique simulated reference for each successful charge."""

    REFERENCE_PREFIX = "SIM-"

    def charge(self, *, amount_paise: int, currency: str, attempt_key: str) -> GatewayResult:
        if amount_paise <= 0:
            raise PaymentGatewayError("The amount must be greater than zero.")
        return GatewayResult(simulated_reference=f"{self.REFERENCE_PREFIX}{secrets.token_hex(8).upper()}")
