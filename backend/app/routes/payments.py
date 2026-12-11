"""Simulated payment endpoints (BPT-113). Every amount is calculated on the server; no client total is read.

GET  /api/payments/due            received batches with their payment state (retailer)
POST /api/payments                pay for one received batch (retailer; Idempotency-Key header required)
GET  /api/payments/sent           payments this retailer initiated (retailer)
GET  /api/payments/received       payments for batches this farmer registered, with totals (farmer)
GET  /api/payments/<id>           one payment, for its payer retailer or its recipient farmer only

Body for POST: {"batch_id": "PB-XXXX-XXXX"}. The payer comes from the signed session. The recipient and the
amount come from the stored batch. Responses: 201 paid, 200 replay of a paid attempt, 402 declined (recorded as
FAILED, never shown as paid), 404 unknown batch, 409 not payable or key reused for another payment.
"""

import re

from flask import Blueprint, current_app, jsonify, request

from app.auth import current_account, require_role
from app.db import get_db
from app.errors import ApiError
from app.models.payment import IDEMPOTENCY_KEY_PATTERN, PAYMENT_STATUS_FAILED
from app.services.batch_identifiers import is_valid_batch_id
from app.services.batch_service import farmer_exists
from app.services.farmer_service import farmer_batches, farmer_summary
from app.services.payment_gateway import SimulatedPaymentGateway
from app.services.payment_service import (
    PaymentBatchNotFoundError,
    PaymentConflictError,
    PaymentNotAllowedError,
    PaymentNotFoundError,
    initiate_payment,
    list_due_for_retailer,
    list_received_by_farmer,
    list_sent_by_retailer,
    payment_for_viewer,
)
from app.services.receipt_service import retailer_exists

payments_bp = Blueprint("payments", __name__)

_KEY_RE = re.compile(IDEMPOTENCY_KEY_PATTERN)


def _active_user_id(role: str) -> int:
    """The signed-in account, re-checked in the database. A stale session gets 401."""
    active = current_account()
    user_id = active["user_id"] if active is not None else None
    exists = retailer_exists if role == "retailer" else farmer_exists
    if not isinstance(user_id, int) or not exists(get_db(), user_id):
        raise ApiError(401, "Your session is no longer valid. Sign in again to continue.")
    return user_id


def _submission_key() -> str:
    key = (request.headers.get("Idempotency-Key") or "").strip()
    if not _KEY_RE.match(key):
        raise ApiError(
            400,
            "An Idempotency-Key header of 8 to 64 letters, digits or hyphens is required, "
            "so that a repeated payment is not recorded twice.",
        )
    return key


def _gateway():
    """The payment gateway for this app. Tests may inject another one through PAYMENT_GATEWAY."""
    return current_app.config.get("PAYMENT_GATEWAY") or SimulatedPaymentGateway()


@payments_bp.get("/payments/due")
@require_role("retailer")
def due_payments():
    _active_user_id("retailer")
    return jsonify({"batches": list_due_for_retailer(get_db())}), 200


@payments_bp.post("/payments")
@require_role("retailer")
def create_payment():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ApiError(400, "Request body must be a JSON object with batch_id.")

    submission_key = _submission_key()
    retailer_id = _active_user_id("retailer")

    batch_id = body.get("batch_id")
    if batch_id is None or (isinstance(batch_id, str) and not batch_id.strip()):
        raise ApiError(400, "Please correct the highlighted fields.", {"batch_id": "Select a batch to pay."})
    if not is_valid_batch_id(batch_id):
        raise ApiError(400, "Please correct the highlighted fields.", {"batch_id": "Batch ID must look like PB-XXXX-XXXX."})

    try:
        payment, created = initiate_payment(
            get_db(),
            retailer_id=retailer_id,
            batch_code=batch_id,
            idempotency_key=submission_key,
            gateway=_gateway(),
        )
    except PaymentBatchNotFoundError as exc:
        raise ApiError(404, "Batch not found.") from exc
    except (PaymentNotAllowedError, PaymentConflictError) as exc:
        raise ApiError(409, str(exc)) from exc

    if payment["status"] == PAYMENT_STATUS_FAILED:
        body = {
            "error": {
                "code": 402,
                "name": "Payment Required",
                "message": "The simulated payment was declined. Nothing was recorded as paid; you can try again.",
            },
            "payment": payment,
        }
        return jsonify(body), 402
    return jsonify({"payment": payment}), (201 if created else 200)


@payments_bp.get("/payments/sent")
@require_role("retailer")
def sent_payments():
    retailer_id = _active_user_id("retailer")
    return jsonify({"payments": list_sent_by_retailer(get_db(), retailer_id)}), 200


@payments_bp.get("/payments/received")
@require_role("farmer")
def received_payments():
    farmer_id = _active_user_id("farmer")
    body = list_received_by_farmer(get_db(), farmer_id)
    # Batch-level totals (value, received, awaiting) come from the same records and rule as the batch list (BPT-113).
    body["batch_summary"] = farmer_summary(farmer_batches(get_db(), farmer_id))
    return jsonify(body), 200


@payments_bp.get("/payments/<int:payment_id>")
@require_role("farmer", "retailer")
def payment_detail(payment_id: int):
    active = current_account()
    user_id = _active_user_id(active["role"])
    try:
        payment = payment_for_viewer(get_db(), user_id, active["role"], payment_id)
    except PaymentNotFoundError as exc:
        raise ApiError(404, "Payment not found.") from exc
    return jsonify({"payment": payment}), 200
