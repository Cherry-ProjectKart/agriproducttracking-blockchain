"""Farmer views of their own batches: payment status, summary totals and shipment-and-payment tracking (BPT-113 fix).

Everything here is read-only and limited to batches registered by the signed-in farmer. The farmer's
identity is always passed in from the session; no farmer ID is read from a request.

Payment state comes from app/services/payment_status.py, the same rule the retailer views use. Timeline
timestamps come only from recorded events (supply_chain_events, shown with their ledger block). A stage that
has not happened is returned as "upcoming" with no timestamp, so no future time is ever shown as fact.
"""

import sqlite3
from typing import Any

from app.models.payment import PAYMENT_COMPLETED_EVENT_TYPE
from app.services.batch_service import list_batches
from app.services.history_service import batch_history
from app.services.payment_status import (
    AWAITING_PAYMENT_STATUSES,
    PAID,
    PAYMENT_DUE,
    PAYMENT_FAILED,
    PAYMENT_NOT_DUE,
    PRICE_NOT_SET,
    batch_payment_status,
)

# The farmer's timeline. The first five stages are shipment and handover; the last two are payment.
TIMELINE_STAGES: tuple[tuple[str, str], ...] = (
    ("registered", "Registered"),
    ("shipped", "Shipped"),
    ("in_transit", "In Transit"),
    ("delivered", "Delivered to Retailer"),
    ("receipt", "Retailer Receipt Confirmed"),
    ("payment_due", "Payment Due"),
    ("payment_completed", "Payment Completed"),
)

_SHIPMENT_STAGE_BY_STATUS = {"Shipped": "shipped", "In Transit": "in_transit", "Delivered to Retailer": "delivered"}


def _payment_rows(conn: sqlite3.Connection, batch_row_ids: list[int]) -> tuple[dict[int, dict], dict[int, dict]]:
    """The paid payment and the latest attempt for each batch id. Read-only."""
    if not batch_row_ids:
        return {}, {}
    placeholders = ", ".join("?" for _ in batch_row_ids)
    paid_rows = conn.execute(
        f"""
        SELECT p.batch_id, p.total_paise, p.simulated_reference, p.completed_at, p.status,
               p.failure_reason, u.display_name AS payer_name
        FROM payments p JOIN users u ON u.id = p.payer_id
        WHERE p.status = 'PAID' AND p.batch_id IN ({placeholders})
        """,
        batch_row_ids,
    ).fetchall()
    latest_rows = conn.execute(
        f"""
        SELECT p.batch_id, p.total_paise, p.simulated_reference, p.completed_at, p.status,
               p.failure_reason, u.display_name AS payer_name
        FROM payments p JOIN users u ON u.id = p.payer_id
        WHERE p.id IN (SELECT MAX(id) FROM payments WHERE batch_id IN ({placeholders}) GROUP BY batch_id)
        """,
        batch_row_ids,
    ).fetchall()
    paid = {row["batch_id"]: dict(row) for row in paid_rows}
    latest = {row["batch_id"]: dict(row) for row in latest_rows}
    return paid, latest


def enrich_batches(conn: sqlite3.Connection, batches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add a `payment` object to each batch view. The batch dicts must come from batch_service (with `id`)."""
    row_ids = [batch["id"] for batch in batches]
    paid, latest = _payment_rows(conn, row_ids)
    enriched = []
    for batch in batches:
        payment = batch_payment_status(batch, paid.get(batch["id"]), latest.get(batch["id"]))
        enriched.append({**batch, "payment": payment})
    return enriched


def farmer_batches(conn: sqlite3.Connection, farmer_id: int) -> list[dict[str, Any]]:
    """The farmer's own batches, newest first, each with its payment status."""
    return enrich_batches(conn, list_batches(conn, farmer_id))


def farmer_summary(enriched_batches: list[dict[str, Any]]) -> dict[str, Any]:
    """Totals calculated from the farmer's own batch and payment records. Nothing is hardcoded.

    total_batch_value_paise sums the agreed value of priced batches. amount_received_paise sums the PAID payments.
    awaiting_payment_paise sums the value still owed (Payment Due or Payment Failed). Both sides are sums of
    integer paise, so they are exact.
    """
    total_value = 0
    received = 0
    awaiting = 0
    paid_count = 0
    awaiting_count = 0
    price_not_set_count = 0
    for batch in enriched_batches:
        payment = batch["payment"]
        if batch["total_value_paise"] is not None:
            total_value += batch["total_value_paise"]
        if payment["status"] == PAID:
            paid_count += 1
            received += payment["amount_received_paise"]
        elif payment["status"] in AWAITING_PAYMENT_STATUSES:
            awaiting_count += 1
            awaiting += payment["amount_due_paise"]
        elif payment["status"] == PRICE_NOT_SET:
            price_not_set_count += 1
    return {
        "currency": "INR",
        "simulated": True,
        "batch_count": len(enriched_batches),
        "total_batch_value_paise": total_value,
        "amount_received_paise": received,
        "awaiting_payment_paise": awaiting,
        "paid_batch_count": paid_count,
        "awaiting_payment_count": awaiting_count,
        "price_not_set_count": price_not_set_count,
    }


def _stage(key: str, label: str, state: str, recorded: bool, timestamp: str | None, detail: str | None,
           ledger_block_index: int | None) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "state": state,  # completed | current | blocked | upcoming
        "recorded": recorded,  # true only when a matching event exists in the record
        "timestamp": timestamp,
        "detail": detail,
        "ledger_block_index": ledger_block_index,
    }


def build_timeline(events: list[dict[str, Any]], payment: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    """Stages for one batch, from its recorded events and its payment status. Returns (stages, current_key).

    Only recorded events set a stage to completed. A stage with no event is never given a timestamp.
    """
    by_stage: dict[str, dict[str, Any]] = {}
    for event in events:
        if event["event_type"] == "PRODUCT_REGISTERED":
            by_stage.setdefault("registered", event)
        elif event["event_type"] == "SHIPMENT_UPDATED" and event["status"] in _SHIPMENT_STAGE_BY_STATUS:
            by_stage.setdefault(_SHIPMENT_STAGE_BY_STATUS[event["status"]], event)
        elif event["event_type"] == "RECEIPT_CONFIRMED":
            by_stage.setdefault("receipt", event)
        elif event["event_type"] == PAYMENT_COMPLETED_EVENT_TYPE:
            by_stage.setdefault("payment_completed", event)

    stages: list[dict[str, Any]] = []
    first_open_found = False
    for key, label in TIMELINE_STAGES[:5]:
        event = by_stage.get(key)
        if event is not None:
            stages.append(
                _stage(key, label, "completed", True, event["timestamp"], event["note"] or event["status"],
                       event["ledger_block_index"])
            )
        elif not first_open_found:
            first_open_found = True
            stages.append(_stage(key, label, "current", False, None, "Not recorded yet", None))
        else:
            stages.append(_stage(key, label, "upcoming", False, None, None, None))

    receipt_event = by_stage.get("receipt")
    status = payment["status"]
    if receipt_event is None:
        stages.append(_stage("payment_due", "Payment Due", "upcoming", False, None,
                             "Available after the retailer confirms receipt", None))
    elif status == PAID:
        stages.append(_stage("payment_due", "Payment Due", "completed", True, receipt_event["timestamp"],
                             "Due from the time of receipt", receipt_event["ledger_block_index"]))
    elif status == PRICE_NOT_SET:
        stages.append(_stage("payment_due", "Payment Due", "blocked", False, receipt_event["timestamp"],
                             "Payment unavailable: this batch has no agreed price", None))
    elif status == PAYMENT_FAILED:
        stages.append(_stage("payment_due", "Payment Due", "current", False, receipt_event["timestamp"],
                             "Latest payment attempt failed; a retry is available", None))
    elif status == PAYMENT_DUE:
        stages.append(_stage("payment_due", "Payment Due", "current", False, receipt_event["timestamp"],
                             "Awaiting the retailer's simulated payment", None))
    else:  # PAYMENT_NOT_DUE with a receipt should not happen; shown as upcoming rather than invented
        stages.append(_stage("payment_due", "Payment Due", "upcoming", False, None, None, None))

    completed_event = by_stage.get("payment_completed")
    if completed_event is not None:
        stages.append(_stage("payment_completed", "Payment Completed", "completed", True,
                             completed_event["timestamp"],
                             f"Simulated transaction {payment['simulated_reference']}",
                             completed_event["ledger_block_index"]))
    else:
        stages.append(_stage("payment_completed", "Payment Completed", "upcoming", False, None,
                             "Not completed yet", None))

    current = next((stage["key"] for stage in stages if stage["state"] in ("current", "blocked")), None)
    return stages, current


def farmer_tracking(conn: sqlite3.Connection, farmer_id: int) -> list[dict[str, Any]]:
    """Shipment-and-payment tracking for each of the farmer's batches. Only batches they own are read."""
    result = []
    for batch in farmer_batches(conn, farmer_id):
        history = batch_history(conn, batch["batch_id"], include_payments=True)
        events = history["events"] if history else []
        stages, current = build_timeline(events, batch["payment"])
        result.append(
            {
                "batch_id": batch["batch_id"],
                "product_name": batch["product_name"],
                "origin": batch["origin"],
                "quantity": batch["quantity"],
                "unit": batch["unit"],
                "current_status": batch["current_status"],
                "unit_price_paise": batch["unit_price_paise"],
                "total_value_paise": batch["total_value_paise"],
                "payment": batch["payment"],
                "current_stage": current,
                "stages": stages,
                "events": events,
            }
        )
    return result

