"""Farmer-side visibility of batches, payments and shipment tracking (BPT-113 defect fix).

These tests drive the real API through every stage: registration, shipment, receipt, failed and successful
payment. They check that the farmer, retailer and ledger all agree on status, amount and reference.
"""

import sqlite3
import uuid

from app.db import connect
from app.services.payment_gateway import PaymentGatewayError
from tests.auth_helpers import sign_in

VALID = {
    "product_name": "Sample Tomatoes",
    "description": "Fictional demonstration product.",
    "quantity": 100,
    "unit": "kg",
    "unit_price": "25.00",
    "origin": "Sample Valley Farm",
    "harvest_date": "2026-10-15",
}
TOTAL_PAISE = 250000  # 100 kg x Rs 25.00 per kg = Rs 2,500.00


class DecliningGateway:
    def charge(self, *, amount_paise, currency, attempt_key):
        raise PaymentGatewayError("Declined by the simulated gateway (test).")


def _key():
    return str(uuid.uuid4())


def _as(client, role):
    assert sign_in(client, role).status_code == 200, role


def _register(client, **changes):
    _as(client, "farmer")
    response = client.post("/api/batches", json=dict(VALID, **changes), headers={"Idempotency-Key": _key()})
    assert response.status_code == 201, response.get_json()
    return response.get_json()["batch"]


def _shipment(client, batch_id, status):
    _as(client, "distributor")
    response = client.post("/api/shipments", json={"batch_id": batch_id, "status": status}, headers={"Idempotency-Key": _key()})
    assert response.status_code == 201, status


def _receive(client, batch_id):
    _as(client, "retailer")
    response = client.post("/api/receipts", json={"batch_id": batch_id}, headers={"Idempotency-Key": _key()})
    assert response.status_code == 201


def _farmer_batch(client, batch_id):
    _as(client, "farmer")
    batches = client.get("/api/batches").get_json()["batches"]
    return next(b for b in batches if b["batch_id"] == batch_id)


def _stage(tracking, key):
    return next(stage for stage in tracking["stages"] if stage["key"] == key)


def _tracking(client, batch_id):
    _as(client, "farmer")
    body = client.get("/api/farmer/tracking").get_json()
    return next(item for item in body["batches"] if item["batch_id"] == batch_id), body["summary"]


# --- Dynamic batch value and tamper resistance -----------------------------------------------------


def test_registered_batch_shows_the_calculated_value_and_not_started_payment(client):
    batch = _register(client)
    assert batch["total_value_paise"] == TOTAL_PAISE
    assert batch["payment"]["status"] == "PAYMENT_NOT_DUE"
    assert batch["payment"]["label"] == "Payment Not Due"
    assert batch["payment"]["amount_received_paise"] is None


def test_client_supplied_total_is_ignored_at_registration(client):
    batch = _register(client, total_value_paise=1, batch_value=1, total="1.00")
    assert batch["total_value_paise"] == TOTAL_PAISE


def test_registration_rejects_a_price_whose_total_is_not_whole_paise(client):
    _as(client, "farmer")
    response = client.post(
        "/api/batches",
        json=dict(VALID, quantity="0.333", unit_price="0.01"),
        headers={"Idempotency-Key": _key()},
    )
    assert response.status_code == 400
    assert "unit_price" in response.get_json()["error"]["details"]


def test_registration_rejects_a_float_price_so_no_binary_rounding_is_used(client):
    _as(client, "farmer")
    response = client.post("/api/batches", json=dict(VALID, unit_price=25.1), headers={"Idempotency-Key": _key()})
    assert response.status_code == 400


def test_decimal_quantity_total_is_exact(client):
    batch = _register(client, quantity="250", unit_price="42.25", product_name="Sample Rice")
    assert batch["total_value_paise"] == 1056250  # Rs 10,562.50


def test_unpriced_legacy_batch_is_price_not_set_and_never_payable(client, db_path):
    batch = _register(client)
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE product_batches SET unit_price_paise = NULL WHERE batch_code = ?", (batch["batch_id"],))
    conn.commit()
    conn.close()
    _shipment_chain(client, batch["batch_id"])
    _receive(client, batch["batch_id"])

    farmer_view = _farmer_batch(client, batch["batch_id"])
    assert farmer_view["payment"]["status"] == "PRICE_NOT_SET"
    assert farmer_view["total_value_paise"] is None
    _as(client, "retailer")
    assert client.post("/api/payments", json={"batch_id": batch["batch_id"]}, headers={"Idempotency-Key": _key()}).status_code == 409


# --- Status across the lifecycle --------------------------------------------------------------------


def _shipment_chain(client, batch_id, upto="Delivered to Retailer"):
    statuses = ["Shipped", "In Transit", "Delivered to Retailer"]
    for status in statuses[: statuses.index(upto) + 1]:
        _shipment(client, batch_id, status)


def test_farmer_status_is_not_due_until_the_retailer_receives_the_batch(client):
    batch = _register(client)
    assert _farmer_batch(client, batch["batch_id"])["payment"]["status"] == "PAYMENT_NOT_DUE"
    _shipment_chain(client, batch["batch_id"], upto="In Transit")
    assert _farmer_batch(client, batch["batch_id"])["payment"]["status"] == "PAYMENT_NOT_DUE"


def test_payment_becomes_due_after_receipt_and_is_paid_only_after_settlement(client):
    batch = _register(client)
    code = batch["batch_id"]
    _shipment_chain(client, code)
    assert _farmer_batch(client, code)["payment"]["status"] == "PAYMENT_NOT_DUE"

    _receive(client, code)
    due = _farmer_batch(client, code)["payment"]
    assert due["status"] == "PAYMENT_DUE"
    assert due["amount_due_paise"] == TOTAL_PAISE

    _as(client, "retailer")
    paid = client.post("/api/payments", json={"batch_id": code}, headers={"Idempotency-Key": _key()})
    assert paid.status_code == 201
    done = _farmer_batch(client, code)["payment"]
    assert done["status"] == "PAID"
    assert done["amount_received_paise"] == TOTAL_PAISE
    assert done["simulated_reference"] == paid.get_json()["payment"]["simulated_reference"]
    assert done["completed_at"] == paid.get_json()["payment"]["completed_at"]
    assert done["retailer_name"]


def test_failed_attempt_is_shown_to_the_farmer_and_can_be_retried(client, app):
    batch = _register(client)
    code = batch["batch_id"]
    _shipment_chain(client, code)
    _receive(client, code)

    app.config["PAYMENT_GATEWAY"] = DecliningGateway()
    try:
        _as(client, "retailer")
        failed = client.post("/api/payments", json={"batch_id": code}, headers={"Idempotency-Key": _key()})
        assert failed.status_code == 402
    finally:
        app.config["PAYMENT_GATEWAY"] = None

    view = _farmer_batch(client, code)["payment"]
    assert view["status"] == "PAYMENT_FAILED"
    assert view["label"] == "Payment Failed"
    assert view["amount_received_paise"] is None  # a failed attempt is never shown as received
    assert view["amount_due_paise"] == TOTAL_PAISE

    _as(client, "retailer")
    assert client.post("/api/payments", json={"batch_id": code}, headers={"Idempotency-Key": _key()}).status_code == 201
    assert _farmer_batch(client, code)["payment"]["status"] == "PAID"


# --- Consistency across Farmer and Retailer -----------------------------------------------------


def test_retailer_and_farmer_report_the_same_status_and_amount(client):
    batch = _register(client)
    code = batch["batch_id"]
    _shipment_chain(client, code)
    _receive(client, code)

    _as(client, "retailer")
    retailer_view = next(item for item in client.get("/api/payments/due").get_json()["batches"] if item["batch_id"] == code)
    farmer_view = _farmer_batch(client, code)
    assert retailer_view["payment_state"] == farmer_view["payment"]["status"] == "PAYMENT_DUE"
    assert retailer_view["total_paise"] == farmer_view["total_value_paise"] == TOTAL_PAISE

    _as(client, "retailer")
    payment = client.post("/api/payments", json={"batch_id": code}, headers={"Idempotency-Key": _key()}).get_json()["payment"]
    _as(client, "retailer")
    retailer_after = next(item for item in client.get("/api/payments/due").get_json()["batches"] if item["batch_id"] == code)
    farmer_after = _farmer_batch(client, code)
    assert retailer_after["payment_state"] == farmer_after["payment"]["status"] == "PAID"
    assert farmer_after["payment"]["amount_received_paise"] == payment["total_paise"] == TOTAL_PAISE


# --- Summary totals ------------------------------------------------------------------------------


def test_farmer_summary_totals_come_from_the_records(client):
    first = _register(client, product_name="Sample A", quantity=100, unit_price="25.00")  # 250000
    second = _register(client, product_name="Sample B", quantity=250, unit_price="42.25")  # 1056250
    _register(client, product_name="Sample C", quantity=10, unit_price="1.00")  # 1000, not received
    for batch in (first, second):
        _shipment_chain(client, batch["batch_id"])
        _receive(client, batch["batch_id"])
    _as(client, "retailer")
    assert client.post("/api/payments", json={"batch_id": first["batch_id"]}, headers={"Idempotency-Key": _key()}).status_code == 201

    _as(client, "farmer")
    body = client.get("/api/batches").get_json()
    summary = body["summary"]
    assert summary["batch_count"] == 3
    assert summary["total_batch_value_paise"] == 250000 + 1056250 + 1000
    assert summary["amount_received_paise"] == 250000
    assert summary["awaiting_payment_paise"] == 1056250
    assert summary["paid_batch_count"] == 1
    assert summary["awaiting_payment_count"] == 1

    incoming = client.get("/api/payments/received").get_json()
    assert incoming["batch_summary"]["amount_received_paise"] == 250000
    assert incoming["summary"]["total_received_paise"] == 250000


# --- Tracking ------------------------------------------------------------------------------------


def test_tracking_stages_are_recorded_only_when_the_event_happened(client):
    batch = _register(client)
    code = batch["batch_id"]

    tracking, _summary = _tracking(client, code)
    assert _stage(tracking, "registered")["state"] == "completed"
    assert _stage(tracking, "registered")["timestamp"]
    assert _stage(tracking, "shipped")["state"] == "current"
    assert _stage(tracking, "shipped")["timestamp"] is None
    assert _stage(tracking, "payment_completed")["state"] == "upcoming"
    assert _stage(tracking, "payment_completed")["timestamp"] is None

    _shipment(client, code, "Shipped")
    _shipment(client, code, "In Transit")
    tracking, _summary = _tracking(client, code)
    assert _stage(tracking, "shipped")["state"] == "completed"
    assert _stage(tracking, "shipped")["timestamp"]
    assert _stage(tracking, "in_transit")["state"] == "completed"
    assert _stage(tracking, "delivered")["state"] == "current"
    assert tracking["current_stage"] == "delivered"


def test_tracking_follows_receipt_and_payment_to_completion(client, db_path):
    batch = _register(client)
    code = batch["batch_id"]
    _shipment_chain(client, code)
    _receive(client, code)

    tracking, _summary = _tracking(client, code)
    assert _stage(tracking, "receipt")["state"] == "completed"
    assert _stage(tracking, "payment_due")["state"] == "current"
    assert _stage(tracking, "payment_completed")["state"] == "upcoming"
    assert tracking["current_stage"] == "payment_due"

    _as(client, "retailer")
    payment = client.post("/api/payments", json={"batch_id": code}, headers={"Idempotency-Key": _key()}).get_json()["payment"]
    tracking, _summary = _tracking(client, code)
    completed = _stage(tracking, "payment_completed")
    assert completed["state"] == "completed"
    assert completed["timestamp"] == payment["completed_at"]
    assert payment["simulated_reference"] in completed["detail"]
    assert completed["ledger_block_index"] is not None
    assert tracking["current_stage"] is None


def test_tracking_shows_the_payment_event_timestamp_matching_the_ledger(client, db_path):
    batch = _register(client)
    code = batch["batch_id"]
    _shipment_chain(client, code)
    _receive(client, code)
    _as(client, "retailer")
    client.post("/api/payments", json={"batch_id": code}, headers={"Idempotency-Key": _key()})

    conn = sqlite3.connect(db_path)
    ledger_timestamp = conn.execute(
        "SELECT l.timestamp FROM ledger_blocks l JOIN supply_chain_events e ON e.id = l.event_id "
        "WHERE e.event_type = 'PAYMENT_COMPLETED'"
    ).fetchone()[0]
    conn.close()
    tracking, _summary = _tracking(client, code)
    assert _stage(tracking, "payment_completed")["timestamp"] == ledger_timestamp


def test_failed_payment_does_not_complete_the_tracking_timeline(client, app):
    batch = _register(client)
    code = batch["batch_id"]
    _shipment_chain(client, code)
    _receive(client, code)
    app.config["PAYMENT_GATEWAY"] = DecliningGateway()
    try:
        _as(client, "retailer")
        client.post("/api/payments", json={"batch_id": code}, headers={"Idempotency-Key": _key()})
    finally:
        app.config["PAYMENT_GATEWAY"] = None

    tracking, _summary = _tracking(client, code)
    assert _stage(tracking, "payment_due")["state"] == "current"
    assert "failed" in _stage(tracking, "payment_due")["detail"].lower()
    assert _stage(tracking, "payment_completed")["state"] == "upcoming"


def test_tracking_contains_only_the_farmers_own_batches(client):
    mine = _register(client, product_name="Sample Mine")
    _as(client, "farmer")
    conn = connect(client.application.config["DATABASE_PATH"])
    conn.execute("INSERT INTO users (display_name, username, role) VALUES ('Other Farmer', 'farmer.other', 'farmer')")
    conn.commit()
    other_id = conn.execute("SELECT id FROM users WHERE username = 'farmer.other'").fetchone()[0]
    conn.close()
    with client.session_transaction() as state:
        state["account_session"] = {"user_id": other_id, "issued_at": __import__("time").time().__int__()}
    other_batch = _register_as_current(client, product_name="Sample Other")

    _as(client, "farmer")
    codes = [item["batch_id"] for item in client.get("/api/farmer/tracking").get_json()["batches"]]
    assert mine["batch_id"] in codes
    assert other_batch["batch_id"] not in codes


def _register_as_current(client, **changes):
    response = client.post("/api/batches", json=dict(VALID, **changes), headers={"Idempotency-Key": _key()})
    assert response.status_code == 201
    return response.get_json()["batch"]


def test_tracking_is_read_only_and_limited_to_the_farmer(client):
    _register(client)
    _as(client, "farmer")
    assert client.post("/api/farmer/tracking", json={"status": "Delivered to Retailer"}).status_code == 405
    for role in ("distributor", "retailer"):
        _as(client, role)
        assert client.get("/api/farmer/tracking").status_code == 403
    client.delete("/api/session")
    assert client.get("/api/farmer/tracking").status_code == 401


def test_ledger_payment_event_matches_the_farmer_batch_amount(client, db_path):
    batch = _register(client)
    code = batch["batch_id"]
    _shipment_chain(client, code)
    _receive(client, code)
    _as(client, "retailer")
    client.post("/api/payments", json={"batch_id": code}, headers={"Idempotency-Key": _key()})

    import json

    conn = sqlite3.connect(db_path)
    payload = conn.execute(
        "SELECT l.event_payload FROM ledger_blocks l JOIN supply_chain_events e ON e.id = l.event_id "
        "WHERE e.event_type = 'PAYMENT_COMPLETED'"
    ).fetchone()[0]
    conn.close()
    data = json.loads(payload)
    assert data["batch_id"] == code
    assert data["amount_paise"] == _farmer_batch(client, code)["total_value_paise"] == TOTAL_PAISE
    assert data["currency"] == "INR"
