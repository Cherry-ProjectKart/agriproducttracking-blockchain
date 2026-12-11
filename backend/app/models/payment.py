"""Simulated payment rules and constants (BPT-113).

Payments are simulated for the academic demonstration. No real money moves, and no payment provider
is connected. A batch is payable once a retailer has received it and it has an agreed unit price.
Exactly one PAID payment may exist per batch; FAILED attempts may be retried with a new request.
"""

from typing import Final

PAYMENT_CURRENCY: Final[str] = "INR"

PAYMENT_STATUS_PENDING: Final[str] = "PENDING"
PAYMENT_STATUS_PAID: Final[str] = "PAID"
PAYMENT_STATUS_FAILED: Final[str] = "FAILED"

# Ledger and supply-chain event types for payment outcomes. Recorded only through the payment service.
PAYMENT_COMPLETED_EVENT_TYPE: Final[str] = "PAYMENT_COMPLETED"
PAYMENT_FAILED_EVENT_TYPE: Final[str] = "PAYMENT_FAILED"
PAYMENT_EVENT_TYPES: Final[tuple[str, ...]] = (PAYMENT_COMPLETED_EVENT_TYPE, PAYMENT_FAILED_EVENT_TYPE)

PAYMENT_ACTOR_ROLE: Final[str] = "retailer"
PAYER_ROLE: Final[str] = "retailer"
RECIPIENT_ROLE: Final[str] = "farmer"

PAID_EVENT_STATUS: Final[str] = "Paid"
FAILED_EVENT_STATUS: Final[str] = "Payment failed"

# The notice every payment response and page carries. Kept here so API and UI wording stay identical.
SIMULATED_NOTICE: Final[str] = "SIMULATED PAYMENT — NO REAL MONEY TRANSFERRED"

# Batch payment states shown to the retailer.
PAYMENT_DUE: Final[str] = "DUE"
PAYMENT_PRICE_NOT_SET: Final[str] = "PRICE_NOT_SET"
PAYMENT_ALREADY_PAID: Final[str] = "PAID"

# Idempotency-Key header: letters, digits and hyphens, 8 to 64 characters (a UUID fits).
IDEMPOTENCY_KEY_PATTERN: Final[str] = r"^[A-Za-z0-9-]{8,64}$"
