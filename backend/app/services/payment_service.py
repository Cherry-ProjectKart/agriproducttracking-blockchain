"""Simulated Farmer-Retailer payment settlement (BPT-113).

A retailer pays for a batch that is "Received by Retailer" and has an agreed unit price. The server
does all of the work:

1. Eligibility is checked inside one IMMEDIATE write transaction: the batch is received, it has a price,
   and no PAID payment exists for it.
2. The amount is computed from the persisted quantity and unit price. The farmer recipient is the batch's
   registered owner. Nothing from the request body sets an amount, a recipient or a payer.
3. A PENDING attempt row is written, and the simulated gateway is called (no network, no money moves).
4. On success, the attempt becomes PAID with a simulated reference, and a PAYMENT_COMPLETED event and its
   ledger block are written in the same transaction. On a declined charge, the attempt becomes FAILED and a
   PAYMENT_FAILED event is recorded. A failed attempt is never shown as paid.
5. Any unexpected error rolls the whole transaction back, so no partial payment or ledger block remains.

Idempotency: every request carries an Idempotency-Key. A repeated key returns the stored attempt and writes
nothing. Exactly one PAID row per batch is enforced by a partial unique index. Concurrent requests are
serialised by BEGIN IMMEDIATE.
"""

import sqlite3
from typing import Any

from app.models.payment import (
    FAILED_EVENT_STATUS,
    PAID_EVENT_STATUS,
    PAYMENT_ACTOR_ROLE,
    PAYMENT_COMPLETED_EVENT_TYPE,
    PAYMENT_CURRENCY,
    PAYMENT_DUE,
    PAYMENT_FAILED_EVENT_TYPE,
    PAYMENT_PRICE_NOT_SET,
    PAYMENT_STATUS_FAILED,
    PAYMENT_STATUS_PAID,
    PAYMENT_STATUS_PENDING,
    SIMULATED_NOTICE,
)
from app.models.receipt import RECEIVED_STATUS
from app.services import money
from app.services.ledger_service import append_block, payment_event_data, utc_timestamp
from app.services.payment_gateway import PaymentGatewayError
from app.services.payment_status import PRICE_NOT_SET as PAYMENT_PRICE_NOT_SET_CODE

PRICE_NOT_SET_MESSAGE = "Payment unavailable — price not set"


class PaymentNotAllowedError(Exception):
    """Raised when the batch is not payable now. The message says why."""


class PaymentBatchNotFoundError(LookupError):
    """Raised when no batch has the given batch ID."""


class PaymentConflictError(Exception):
    """Raised when an Idempotency-Key was already used for a different batch or payer."""


class PaymentNotFoundError(LookupError):
    """Raised when a payment does not exist or the viewer may not see it."""


_PAYMENT_SELECT = """
SELECT p.id, p.batch_id, p.recipient_id, p.payer_id, p.quantity, p.unit, p.unit_price_paise,
       p.total_paise, p.currency, p.status, p.simulated_reference, p.failure_reason,
       p.created_at, p.completed_at, b.batch_code, b.product_name,
       farmer.display_name AS farmer_name, retailer.display_name AS retailer_name
FROM payments p
JOIN product_batches b ON b.id = p.batch_id
JOIN users farmer ON farmer.id = p.recipient_id
JOIN users retailer ON retailer.id = p.payer_id
"""


def _payment_view(row: sqlite3.Row) -> dict[str, Any]:
    """The payment as the API returns it. Amounts are integer paise; the UI formats them as rupees."""
    return {
        "payment_id": row["id"],
        "batch_id": row["batch_code"],
        "product_name": row["product_name"],
        "farmer_name": row["farmer_name"],
        "retailer_name": row["retailer_name"],
        "quantity": row["quantity"],
        "unit": row["unit"],
        "unit_price_paise": row["unit_price_paise"],
        "total_paise": row["total_paise"],
        "currency": row["currency"],
        "status": row["status"],
        "simulated_reference": row["simulated_reference"],
        "failure_reason": row["failure_reason"],
        "created_at": row["created_at"],
        "completed_at": row["completed_at"],
        "simulated": True,
        "notice": SIMULATED_NOTICE,
    }


def _payment_by_id(conn: sqlite3.Connection, payment_id: int) -> dict[str, Any]:
    row = conn.execute(f"{_PAYMENT_SELECT} WHERE p.id = ?", (payment_id,)).fetchone()
    return _payment_view(row)


def _paid_payment_exists(conn: sqlite3.Connection, batch_row_id: int) -> bool:
    return conn.execute(
        "SELECT 1 FROM payments WHERE batch_id = ? AND status = ?", (batch_row_id, PAYMENT_STATUS_PAID)
    ).fetchone() is not None


def batch_has_paid_now(conn: sqlite3.Connection, batch_code: str) -> bool:
    """True when the batch has a PAID payment. Used after a rollback, when the batch row is re-read."""
    return conn.execute(
        """
        SELECT 1 FROM payments p JOIN product_batches b ON b.id = p.batch_id
        WHERE b.batch_code = ? AND p.status = ?
        """,
        (batch_code, PAYMENT_STATUS_PAID),
    ).fetchone() is not None


def _batch_for_payment(conn: sqlite3.Connection, batch_code: str) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT id, batch_code, product_name, quantity, unit, unit_price_paise, current_status, created_by
        FROM product_batches WHERE batch_code = ?
        """,
        (batch_code,),
    ).fetchone()


def list_due_for_retailer(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Every received batch with its payment status (BPT-113 fix).

    The status comes from app/services/payment_status.py through farmer_service.enrich_batches, the same rule
    the farmer views use. Shared across retailers, as receipt lists are.
    """
    from app.services.farmer_service import enrich_batches  # local import: farmer_service reads payments too

    rows = conn.execute(
        """
        SELECT b.id, b.batch_code, b.product_name, b.quantity, b.unit, b.unit_price_paise,
               b.current_status, farmer.display_name AS farmer_name,
               (SELECT MAX(e.event_timestamp) FROM supply_chain_events e
                WHERE e.batch_id = b.id AND e.event_type = 'RECEIPT_CONFIRMED') AS received_at
        FROM product_batches b
        JOIN users farmer ON farmer.id = b.created_by
        WHERE b.batch_code IS NOT NULL AND b.current_status = ?
        ORDER BY received_at DESC, b.id DESC
        """,
        (RECEIVED_STATUS,),
    ).fetchall()
    batches = []
    for row in rows:
        total = (
            money.total_paise(row["quantity"], row["unit_price_paise"])
            if row["unit_price_paise"] is not None
            else None
        )
        batches.append(
            {
                "id": row["id"],
                "batch_id": row["batch_code"],
                "product_name": row["product_name"],
                "farmer_name": row["farmer_name"],
                "quantity": row["quantity"],
                "unit": row["unit"],
                "unit_price_paise": row["unit_price_paise"],
                "total_value_paise": total,
                "current_status": row["current_status"],
                "received_at": row["received_at"],
            }
        )
    result = []
    for batch in enrich_batches(conn, batches):
        payment = batch["payment"]
        result.append(
            {
                "batch_id": batch["batch_id"],
                "product_name": batch["product_name"],
                "farmer_name": batch["farmer_name"],
                "quantity": batch["quantity"],
                "unit": batch["unit"],
                "unit_price_paise": batch["unit_price_paise"],
                "total_paise": batch["total_value_paise"],
                "received_at": batch["received_at"],
                "payment_state": payment["status"],
                "payment_label": payment["label"],
                "can_pay": payment["can_pay"],
                "unavailable_reason": (
                    PRICE_NOT_SET_MESSAGE if payment["status"] == PAYMENT_PRICE_NOT_SET_CODE else None
                ),
                "latest_attempt_status": payment["latest_attempt_status"],
                "failure_reason": payment["failure_reason"],
                "paid_payment_id": None,
            }
        )
    return result


def list_sent_by_retailer(conn: sqlite3.Connection, retailer_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        f"{_PAYMENT_SELECT} WHERE p.payer_id = ? ORDER BY p.created_at DESC, p.id DESC", (retailer_id,)
    ).fetchall()
    return [_payment_view(row) for row in rows]


def list_received_by_farmer(conn: sqlite3.Connection, farmer_id: int) -> dict[str, Any]:
    """Payments for batches this farmer registered, newest first, with simple totals (BPT-113)."""
    rows = conn.execute(
        f"{_PAYMENT_SELECT} WHERE p.recipient_id = ? ORDER BY p.created_at DESC, p.id DESC", (farmer_id,)
    ).fetchall()
    payments = [_payment_view(row) for row in rows]
    paid = [payment for payment in payments if payment["status"] == PAYMENT_STATUS_PAID]
    return {
        "summary": {
            "total_received_paise": sum(payment["total_paise"] for payment in paid),
            "paid_count": len(paid),
            "pending_count": sum(1 for p in payments if p["status"] == PAYMENT_STATUS_PENDING),
            "failed_count": sum(1 for p in payments if p["status"] == PAYMENT_STATUS_FAILED),
            "currency": PAYMENT_CURRENCY,
            "simulated": True,
            "notice": SIMULATED_NOTICE,
        },
        "payments": payments,
    }


def payment_for_viewer(conn: sqlite3.Connection, user_id: int, role: str, payment_id: int) -> dict[str, Any]:
    """One payment, if the viewer is its payer (retailer) or its recipient (farmer). Otherwise not found."""
    row = conn.execute(f"{_PAYMENT_SELECT} WHERE p.id = ?", (payment_id,)).fetchone()
    if row is None:
        raise PaymentNotFoundError(payment_id)
    allowed = (role == "retailer" and row["payer_id"] == user_id) or (role == "farmer" and row["recipient_id"] == user_id)
    if not allowed:
        raise PaymentNotFoundError(payment_id)
    return _payment_view(row)


def _find_by_key(conn: sqlite3.Connection, idempotency_key: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM payments WHERE idempotency_key = ?", (idempotency_key,)).fetchone()


def _record_success(
    conn: sqlite3.Connection, payment_id: int, batch: sqlite3.Row, total: int, reference: str, timestamp: str
) -> None:
    event_cursor = conn.execute(
        """
        INSERT INTO supply_chain_events (batch_id, event_type, actor_role, status, note, event_timestamp)
        VALUES (?, ?, ?, ?, NULL, ?)
        """,
        (batch["id"], PAYMENT_COMPLETED_EVENT_TYPE, PAYMENT_ACTOR_ROLE, PAID_EVENT_STATUS, timestamp),
    )
    event_id = event_cursor.lastrowid
    conn.execute(
        """
        UPDATE payments
        SET status = ?, simulated_reference = ?, completed_at = ?, event_id = ?
        WHERE id = ?
        """,
        (PAYMENT_STATUS_PAID, reference, timestamp, event_id, payment_id),
    )
    append_block(
        conn,
        payment_event_data(
            event_id=event_id,
            event_type=PAYMENT_COMPLETED_EVENT_TYPE,
            batch_id=batch["batch_code"],
            payment_id=payment_id,
            status=PAID_EVENT_STATUS,
            amount_paise=total,
            currency=PAYMENT_CURRENCY,
            simulated_reference=reference,
            event_timestamp=timestamp,
        ),
        event_id,
        timestamp=timestamp,
    )


def _record_failure(
    conn: sqlite3.Connection, payment_id: int, batch: sqlite3.Row, total: int, reason: str, timestamp: str
) -> None:
    event_cursor = conn.execute(
        """
        INSERT INTO supply_chain_events (batch_id, event_type, actor_role, status, note, event_timestamp)
        VALUES (?, ?, ?, ?, NULL, ?)
        """,
        (batch["id"], PAYMENT_FAILED_EVENT_TYPE, PAYMENT_ACTOR_ROLE, FAILED_EVENT_STATUS, timestamp),
    )
    event_id = event_cursor.lastrowid
    conn.execute(
        "UPDATE payments SET status = ?, failure_reason = ?, event_id = ? WHERE id = ?",
        (PAYMENT_STATUS_FAILED, reason, event_id, payment_id),
    )
    append_block(
        conn,
        payment_event_data(
            event_id=event_id,
            event_type=PAYMENT_FAILED_EVENT_TYPE,
            batch_id=batch["batch_code"],
            payment_id=payment_id,
            status=FAILED_EVENT_STATUS,
            amount_paise=total,
            currency=PAYMENT_CURRENCY,
            simulated_reference=None,
            event_timestamp=timestamp,
            failure_reason=reason,
        ),
        event_id,
        timestamp=timestamp,
    )


def initiate_payment(
    conn: sqlite3.Connection, *, retailer_id: int, batch_code: str, idempotency_key: str, gateway: Any
) -> tuple[dict[str, Any], bool]:
    """Attempt the simulated payment for one received batch. Returns (payment, created).

    created is False when the Idempotency-Key was already used for this batch by this retailer; the stored
    attempt is returned and nothing is written. The caller checks payment["status"] to choose the response.
    """
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    try:
        existing = _find_by_key(conn, idempotency_key)
        if existing is not None:
            batch_for_key = conn.execute(
                "SELECT batch_code FROM product_batches WHERE id = ?", (existing["batch_id"],)
            ).fetchone()
            if existing["payer_id"] != retailer_id or batch_for_key["batch_code"] != batch_code:
                raise PaymentConflictError("This submission key was already used for a different payment.")
            conn.commit()
            return _payment_by_id(conn, existing["id"]), False

        batch = _batch_for_payment(conn, batch_code)
        if batch is None:
            raise PaymentBatchNotFoundError(batch_code)
        if batch["current_status"] != RECEIVED_STATUS:
            raise PaymentNotAllowedError(
                "This batch has not been received by a retailer yet, so it cannot be paid."
            )
        if batch["unit_price_paise"] is None:
            raise PaymentNotAllowedError(PRICE_NOT_SET_MESSAGE)
        if _paid_payment_exists(conn, batch["id"]):
            raise PaymentNotAllowedError("This batch has already been paid.")

        try:
            total = money.total_paise(batch["quantity"], batch["unit_price_paise"])
        except money.MoneyError as exc:
            raise PaymentNotAllowedError(str(exc)) from exc

        timestamp = utc_timestamp()
        cursor = conn.execute(
            """
            INSERT INTO payments
                (batch_id, recipient_id, payer_id, quantity, unit, unit_price_paise, total_paise,
                 currency, status, idempotency_key, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                batch["id"],
                batch["created_by"],
                retailer_id,
                batch["quantity"],
                batch["unit"],
                batch["unit_price_paise"],
                total,
                PAYMENT_CURRENCY,
                PAYMENT_STATUS_PENDING,
                idempotency_key,
                timestamp,
            ),
        )
        payment_id = cursor.lastrowid

        try:
            result = gateway.charge(amount_paise=total, currency=PAYMENT_CURRENCY, attempt_key=idempotency_key)
        except PaymentGatewayError as exc:
            _record_failure(conn, payment_id, batch, total, exc.reason, timestamp)
        else:
            _record_success(conn, payment_id, batch, total, result.simulated_reference, timestamp)

        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        # A concurrent request with the same key may have completed first: return its result.
        raced = _find_by_key(conn, idempotency_key)
        if raced is not None:
            return _payment_by_id(conn, raced["id"]), False
        if batch_has_paid_now(conn, batch_code):
            raise PaymentConflictError("This batch already has a successful payment.") from None
        raise
    except Exception:
        conn.rollback()
        raise

    return _payment_by_id(conn, payment_id), True
