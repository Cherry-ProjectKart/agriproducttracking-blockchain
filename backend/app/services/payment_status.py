"""One definition of a batch's payment status, shared by the Farmer and Retailer views (BPT-113 defect fix).

Every view derives payment state with batch_payment_status(). Keeping a single rule is what stops the
retailer's Payments Due list, the farmer's batch list, the farmer's payment history and the tracking
timeline from disagreeing.

Statuses, in order of precedence:
    PRICE_NOT_SET   no agreed price was ever recorded (existing batches). Never payable.
    PAID            a successful simulated payment exists and was recorded on the ledger.
    PAYMENT_NOT_DUE the batch has not been received by a retailer yet.
    PAYMENT_FAILED  received, unpaid, and the latest attempt was declined. Retry is allowed.
    PAYMENT_DUE     received, priced and unpaid. Payable.

There is no "processing" status: settlement is one synchronous transaction, so no intermediate state
can be observed. Payment amounts always come from the stored batch; this module never recalculates from
request data.
"""

from typing import Any

from app.models.payment import PAYMENT_STATUS_FAILED
from app.models.receipt import RECEIVED_STATUS

PRICE_NOT_SET = "PRICE_NOT_SET"
PAID = "PAID"
PAYMENT_NOT_DUE = "PAYMENT_NOT_DUE"
PAYMENT_FAILED = "PAYMENT_FAILED"
PAYMENT_DUE = "PAYMENT_DUE"

PAYMENT_STATUS_LABELS: dict[str, str] = {
    PRICE_NOT_SET: "Price Not Set",
    PAID: "Paid",
    PAYMENT_NOT_DUE: "Payment Not Due",
    PAYMENT_FAILED: "Payment Failed",
    PAYMENT_DUE: "Payment Due",
}

# Statuses for which money is still owed to the farmer.
AWAITING_PAYMENT_STATUSES = (PAYMENT_DUE, PAYMENT_FAILED)


def batch_payment_status(
    batch: dict[str, Any],
    paid_payment: dict[str, Any] | None,
    latest_attempt: dict[str, Any] | None,
) -> dict[str, Any]:
    """The payment view of one batch, built only from stored records.

    batch needs unit_price_paise, total_value_paise, current_status and batch_id.
    paid_payment and latest_attempt are payment rows (dicts with status, total_paise, simulated_reference,
    completed_at, payer_name, failure_reason) or None.
    """
    if batch["unit_price_paise"] is None:
        status = PRICE_NOT_SET
    elif paid_payment is not None:
        status = PAID
    elif batch["current_status"] != RECEIVED_STATUS:
        status = PAYMENT_NOT_DUE
    elif latest_attempt is not None and latest_attempt["status"] == PAYMENT_STATUS_FAILED:
        status = PAYMENT_FAILED
    else:
        status = PAYMENT_DUE

    shown = paid_payment or latest_attempt
    return {
        "status": status,
        "label": PAYMENT_STATUS_LABELS[status],
        "can_pay": status in (PAYMENT_DUE, PAYMENT_FAILED),
        "amount_due_paise": batch["total_value_paise"] if status in AWAITING_PAYMENT_STATUSES else None,
        "amount_received_paise": paid_payment["total_paise"] if paid_payment is not None else None,
        "simulated_reference": paid_payment["simulated_reference"] if paid_payment is not None else None,
        "completed_at": paid_payment["completed_at"] if paid_payment is not None else None,
        "latest_attempt_status": latest_attempt["status"] if latest_attempt is not None else None,
        "failure_reason": latest_attempt["failure_reason"]
        if latest_attempt is not None and latest_attempt["status"] == PAYMENT_STATUS_FAILED
        else None,
        "retailer_name": shown["payer_name"] if shown is not None else None,
        "simulated": True,
    }
