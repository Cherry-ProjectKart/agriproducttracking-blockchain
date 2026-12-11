"""Simulated Farmer-Retailer payments (BPT-113): eligibility, calculation, idempotency, failure, ledger and access.

Every payment is simulated. No payment provider is connected and no money moves. These tests never call a
network service: the gateway is either the local simulator or a test double injected through app config.
"""

import json
import sqlite3
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.db import connect, init_db
from app.models.payment import SIMULATED_NOTICE
from app.services.batch_service import register_batch, validate_batch_input
from app.services.ledger_verification import verify_ledger
from app.services.payment_gateway import GatewayResult, PaymentGatewayError
from app.services.payment_service import PaymentNotAllowedError, initiate_payment
from app.services.receipt_service import confirm_receipt
from app.services.shipment_service import record_shipment

from tests.auth_helpers import sign_in

VALID = {
    "product_name": "Tomatoes",
    "description": "Vine-ripened.",
    "quantity": 100,
    "unit": "kg",
    "origin": "Green Valley Farm",
    "harvest_date": "2026-10-15",
    "unit_price": "25.00",
}
# 100 kg at Rs 25 per kg is Rs 2,500, which is 250000 paise.
EXPECTED_TOTAL_PAISE = 250000


class DecliningGateway:
    """Test double: every charge is declined. Used to check the failure path without any real provider."""

    def charge(self, *, amount_paise, currency, attempt_key):
        raise PaymentGatewayError("Declined by the simulated gateway (test).")


def _key():
    return str(uuid.uuid4())


def _insert_user(db_path, display_name, username, role):
    conn = connect(db_path)
    try:
        conn.execute(
            "INSERT INTO users (display_name, username, role) VALUES (?, ?, ?)", (display_name, username, role)
        )
        conn.commit()
        return conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()[0]
    finally:
        conn.close()


def _session_as(client, user_id):
    """Act as an existing account by setting its session directly (for access-control checks only)."""
    with client.session_transaction() as session_state:
        session_state["account_session"] = {"user_id": user_id, "issued_at": int(time.time())}


def _sign_in_as(client, role):
    response = sign_in(client, role)
    assert response.status_code == 200, role
    return response


def _farmer_batch(client, **changes):
    _sign_in_as(client, "farmer")
    response = client.post("/api/batches", json=dict(VALID, **changes), headers={"Idempotency-Key": _key()})
    assert response.status_code == 201
    return response.get_json()["batch"]


def _ship_to_retailer(client, batch_id):
    _sign_in_as(client, "distributor")
    for status in ("Shipped", "In Transit", "Delivered to Retailer"):
        response = client.post(
            "/api/shipments", json={"batch_id": batch_id, "status": status}, headers={"Idempotency-Key": _key()}
        )
        assert response.status_code == 201, status


def _receive(client, batch_id):
    _sign_in_as(client, "retailer")
    response = client.post("/api/receipts", json={"batch_id": batch_id}, headers={"Idempotency-Key": _key()})
    assert response.status_code == 201


def _received_batch(client, **changes):
    batch = _farmer_batch(client, **changes)
    _ship_to_retailer(client, batch["batch_id"])
    _receive(client, batch["batch_id"])
    return batch


def _pay(client, batch_id, key=None):
    _sign_in_as(client, "retailer")
    return client.post("/api/payments", json={"batch_id": batch_id}, headers={"Idempotency-Key": key or _key()})


def _scalar(db_path, sql, params=()):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(sql, params).fetchone()[0]
    finally:
        conn.close()


def _run(db_path, sql):
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(sql)
        conn.commit()
    finally:
        conn.close()


def _ledger_blocks(db_path):
    conn = sqlite3.connect(db_path)
    try:
        return [tuple(row) for row in conn.execute("SELECT * FROM ledger_blocks ORDER BY block_index")]
    finally:
        conn.close()


# --- Eligibility ---------------------------------------------------------------------------------


def test_payment_is_unavailable_before_retailer_receipt(client):
    batch = _farmer_batch(client)
    response = _pay(client, batch["batch_id"])
    assert response.status_code == 409


def test_payment_is_unavailable_for_a_batch_with_no_price(client, db_path):
    batch = _received_batch(client)
    _run(db_path, f"UPDATE product_batches SET unit_price_paise = NULL WHERE batch_code = '{batch['batch_id']}'")
    response = _pay(client, batch["batch_id"])
    assert response.status_code == 409
    assert response.get_json()["error"]["message"] == "Payment unavailable — price not set"


def test_payment_is_available_after_receipt_and_is_listed_as_due(client):
    batch = _received_batch(client)
    _sign_in_as(client, "retailer")
    due = {item["batch_id"]: item for item in client.get("/api/payments/due").get_json()["batches"]}
    assert due[batch["batch_id"]]["payment_state"] == "PAYMENT_DUE"
    assert due[batch["batch_id"]]["total_paise"] == EXPECTED_TOTAL_PAISE


def test_payment_is_unavailable_after_a_successful_payment(client):
    batch = _received_batch(client)
    assert _pay(client, batch["batch_id"]).status_code == 201
    second = _pay(client, batch["batch_id"])
    assert second.status_code == 409


def test_farmer_cannot_initiate_payment(client):
    batch = _received_batch(client)
    _sign_in_as(client, "farmer")
    response = client.post("/api/payments", json={"batch_id": batch["batch_id"]}, headers={"Idempotency-Key": _key()})
    assert response.status_code == 403


def test_distributor_cannot_initiate_payment(client):
    batch = _received_batch(client)
    _sign_in_as(client, "distributor")
    response = client.post("/api/payments", json={"batch_id": batch["batch_id"]}, headers={"Idempotency-Key": _key()})
    assert response.status_code == 403


def test_signed_out_request_is_rejected(client):
    batch = _received_batch(client)
    client.delete("/api/session")
    response = client.post("/api/payments", json={"batch_id": batch["batch_id"]}, headers={"Idempotency-Key": _key()})
    assert response.status_code == 401


def test_unknown_batch_is_not_found(client):
    _sign_in_as(client, "retailer")
    response = client.post("/api/payments", json={"batch_id": "PB-AAAA-AAAA"}, headers={"Idempotency-Key": _key()})
    assert response.status_code == 404


def test_payment_requires_an_idempotency_key(client):
    batch = _received_batch(client)
    _sign_in_as(client, "retailer")
    response = client.post("/api/payments", json={"batch_id": batch["batch_id"]})
    assert response.status_code == 400


# --- Calculation and recipient -----------------------------------------------------------------


def test_successful_payment_uses_the_server_amount_and_the_batch_owner(client, db_path):
    batch = _received_batch(client)
    response = _pay(client, batch["batch_id"])
    assert response.status_code == 201
    payment = response.get_json()["payment"]
    assert payment["status"] == "PAID"
    assert payment["total_paise"] == EXPECTED_TOTAL_PAISE
    assert payment["unit_price_paise"] == 2500
    assert payment["currency"] == "INR"
    assert payment["notice"] == SIMULATED_NOTICE
    assert payment["simulated"] is True

    farmer_id = _scalar(db_path, "SELECT id FROM users WHERE username = 'demo.farmer'")
    recipient = _scalar(db_path, "SELECT recipient_id FROM payments WHERE id = ?", (payment["payment_id"],))
    assert recipient == farmer_id


def test_request_body_cannot_change_amount_recipient_or_payer(client, db_path):
    batch = _received_batch(client)
    _sign_in_as(client, "retailer")
    response = client.post(
        "/api/payments",
        json={"batch_id": batch["batch_id"], "total_paise": 1, "amount": 1, "recipient_id": 999, "payer_id": 999, "farmer_id": 999},
        headers={"Idempotency-Key": _key()},
    )
    assert response.status_code == 201
    assert response.get_json()["payment"]["total_paise"] == EXPECTED_TOTAL_PAISE
    assert _scalar(db_path, "SELECT total_paise FROM payments") == EXPECTED_TOTAL_PAISE


def test_simulated_references_are_unique_and_marked_simulated(client, db_path):
    first = _received_batch(client)
    second = _received_batch(client)
    ref_a = _pay(client, first["batch_id"]).get_json()["payment"]["simulated_reference"]
    ref_b = _pay(client, second["batch_id"]).get_json()["payment"]["simulated_reference"]
    assert ref_a.startswith("SIM-") and ref_b.startswith("SIM-")
    assert ref_a != ref_b


# --- Idempotency and duplicates --------------------------------------------------------------


def test_same_key_returns_the_same_payment_without_a_duplicate(client, db_path):
    batch = _received_batch(client)
    key = _key()
    first = _pay(client, batch["batch_id"], key=key)
    again = _pay(client, batch["batch_id"], key=key)
    assert first.status_code == 201
    assert again.status_code == 200
    assert first.get_json()["payment"]["payment_id"] == again.get_json()["payment"]["payment_id"]
    assert _scalar(db_path, "SELECT COUNT(*) FROM payments") == 1
    assert _scalar(db_path, "SELECT COUNT(*) FROM supply_chain_events WHERE event_type = 'PAYMENT_COMPLETED'") == 1


def test_key_reused_for_a_different_batch_is_a_conflict(client):
    first = _received_batch(client)
    second = _received_batch(client)
    key = _key()
    assert _pay(client, first["batch_id"], key=key).status_code == 201
    assert _pay(client, second["batch_id"], key=key).status_code == 409


# --- Failure and safe retry --------------------------------------------------------------------


def test_failed_gateway_is_recorded_as_failed_and_never_shown_as_paid(client, app, db_path):
    batch = _received_batch(client)
    app.config["PAYMENT_GATEWAY"] = DecliningGateway()
    try:
        response = _pay(client, batch["batch_id"])
    finally:
        app.config["PAYMENT_GATEWAY"] = None
    assert response.status_code == 402
    body = response.get_json()
    assert body["payment"]["status"] == "FAILED"
    assert body["payment"]["simulated_reference"] is None
    assert body["payment"]["failure_reason"]
    assert _scalar(db_path, "SELECT COUNT(*) FROM payments WHERE status = 'PAID'") == 0
    assert _scalar(db_path, "SELECT COUNT(*) FROM supply_chain_events WHERE event_type = 'PAYMENT_COMPLETED'") == 0
    assert _scalar(db_path, "SELECT COUNT(*) FROM supply_chain_events WHERE event_type = 'PAYMENT_FAILED'") == 1


def test_failed_batch_can_be_paid_safely_with_a_new_key(client, app, db_path):
    batch = _received_batch(client)
    app.config["PAYMENT_GATEWAY"] = DecliningGateway()
    try:
        assert _pay(client, batch["batch_id"]).status_code == 402
    finally:
        app.config["PAYMENT_GATEWAY"] = None

    retry = _pay(client, batch["batch_id"])
    assert retry.status_code == 201
    assert _scalar(db_path, "SELECT COUNT(*) FROM payments WHERE status = 'PAID'") == 1
    assert _scalar(db_path, "SELECT COUNT(*) FROM payments WHERE status = 'FAILED'") == 1


def test_repeating_a_failed_key_does_not_create_a_new_attempt(client, app, db_path):
    batch = _received_batch(client)
    key = _key()
    app.config["PAYMENT_GATEWAY"] = DecliningGateway()
    try:
        assert _pay(client, batch["batch_id"], key=key).status_code == 402
        assert _pay(client, batch["batch_id"], key=key).status_code == 402
    finally:
        app.config["PAYMENT_GATEWAY"] = None
    assert _scalar(db_path, "SELECT COUNT(*) FROM payments") == 1


# --- Access to payment records ----------------------------------------------------------------


def test_retailer_sees_only_the_payments_they_initiated(client, db_path):
    batch = _received_batch(client)
    payment_id = _pay(client, batch["batch_id"]).get_json()["payment"]["payment_id"]

    # A second retailer account (no shared sign-in) cannot see the first retailer's payment.
    other_id = _insert_user(db_path, "Other Retailer", "retailer.other", "retailer")
    _session_as(client, other_id)
    assert client.get("/api/payments/sent").get_json()["payments"] == []
    assert client.get(f"/api/payments/{payment_id}").status_code == 404

    _sign_in_as(client, "retailer")
    assert client.get(f"/api/payments/{payment_id}").status_code == 200
    sent = client.get("/api/payments/sent").get_json()["payments"]
    assert [p["payment_id"] for p in sent] == [payment_id]


def test_farmer_sees_incoming_payments_for_their_batches_only(client):
    batch = _received_batch(client)
    payment_id = _pay(client, batch["batch_id"]).get_json()["payment"]["payment_id"]

    _sign_in_as(client, "farmer")
    body = client.get("/api/payments/received").get_json()
    assert body["summary"]["paid_count"] == 1
    assert body["summary"]["total_received_paise"] == EXPECTED_TOTAL_PAISE
    assert body["summary"]["simulated"] is True
    assert [p["payment_id"] for p in body["payments"]] == [payment_id]
    assert client.get(f"/api/payments/{payment_id}").status_code == 200


def test_other_farmers_cannot_see_a_payment(client, db_path):
    batch = _received_batch(client)
    payment_id = _pay(client, batch["batch_id"]).get_json()["payment"]["payment_id"]
    other_id = _insert_user(db_path, "Other Farmer", "farmer.other", "farmer")
    _session_as(client, other_id)
    assert client.get("/api/payments/received").get_json()["payments"] == []
    response = client.get(f"/api/payments/{payment_id}")
    assert response.status_code == 404


def test_other_roles_cannot_read_payment_history(client):
    batch = _received_batch(client)
    _pay(client, batch["batch_id"])
    _sign_in_as(client, "distributor")
    assert client.get("/api/payments/sent").status_code == 403
    assert client.get("/api/payments/received").status_code == 403


def test_unauthenticated_requests_cannot_read_payments(client):
    client.delete("/api/session")
    assert client.get("/api/payments/due").status_code == 401
    assert client.get("/api/payments/received").status_code == 401


def test_payment_detail_shows_the_simulated_notice_and_reference(client):
    batch = _received_batch(client)
    payment = _pay(client, batch["batch_id"]).get_json()["payment"]
    _sign_in_as(client, "retailer")
    detail = client.get(f"/api/payments/{payment['payment_id']}").get_json()["payment"]
    assert detail["simulated_reference"] == payment["simulated_reference"]
    assert detail["notice"] == SIMULATED_NOTICE


# --- Atomicity ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "table", "operation", "when"),
    [
        ("fail_payment_event", "supply_chain_events", "INSERT", "NEW.event_type = 'PAYMENT_COMPLETED'"),
        ("fail_payment_block", "ledger_blocks", "INSERT", "NEW.event_id IS NOT NULL AND (SELECT event_type FROM supply_chain_events WHERE id = NEW.event_id) = 'PAYMENT_COMPLETED'"),
        ("fail_payment_update", "payments", "UPDATE", "NEW.status = 'PAID'"),
    ],
)
def test_failure_during_settlement_leaves_no_paid_payment_event_or_block(client, db_path, name, table, operation, when):
    batch = _received_batch(client)
    blocks_before = _ledger_blocks(db_path)
    _run(db_path, f"CREATE TRIGGER {name} BEFORE {operation} ON {table} WHEN {when} BEGIN SELECT RAISE(ABORT, 'forced failure for test'); END")
    try:
        response = _pay(client, batch["batch_id"])
    finally:
        _run(db_path, f"DROP TRIGGER IF EXISTS {name}")

    assert response.status_code == 500
    assert _scalar(db_path, "SELECT COUNT(*) FROM payments") == 0
    assert _scalar(db_path, "SELECT COUNT(*) FROM supply_chain_events WHERE event_type LIKE 'PAYMENT_%'") == 0
    assert _ledger_blocks(db_path) == blocks_before
    assert _pay(client, batch["batch_id"]).status_code == 201


def test_payment_is_not_created_when_the_gateway_raises_an_unexpected_error(client, app, db_path):
    class Broken:
        def charge(self, **_kwargs):
            raise RuntimeError("unexpected")

    batch = _received_batch(client)
    app.config["PAYMENT_GATEWAY"] = Broken()
    try:
        response = _pay(client, batch["batch_id"])
    finally:
        app.config["PAYMENT_GATEWAY"] = None
    assert response.status_code == 500
    assert _scalar(db_path, "SELECT COUNT(*) FROM payments") == 0


# --- Concurrency (separate database connections) ------------------------------------------------


def _setup_received(tmp_path, name):
    db = str(tmp_path / f"{name}.db")
    init_db(db)
    setup = connect(db)
    setup.execute("INSERT INTO users (display_name, username, role) VALUES ('Farmer', ?, 'farmer')", (f"{name}.farmer",))
    setup.execute("INSERT INTO users (display_name, username, role) VALUES ('Retailer A', ?, 'retailer')", (f"{name}.ra",))
    setup.execute("INSERT INTO users (display_name, username, role) VALUES ('Retailer B', ?, 'retailer')", (f"{name}.rb",))
    setup.commit()
    farmer_id = setup.execute("SELECT id FROM users WHERE username = ?", (f"{name}.farmer",)).fetchone()[0]
    retailer_a = setup.execute("SELECT id FROM users WHERE username = ?", (f"{name}.ra",)).fetchone()[0]
    retailer_b = setup.execute("SELECT id FROM users WHERE username = ?", (f"{name}.rb",)).fetchone()[0]
    batch, _ = register_batch(setup, farmer_id, f"{name}-batch-key-01", validate_batch_input(VALID))
    code = batch["batch_id"]
    for status in ("Shipped", "In Transit", "Delivered to Retailer"):
        record_shipment(setup, f"{name}-{status[:4]}-ship".replace(" ", "") + "-key01", {"batch_id": code, "status": status, "note": None})
    confirm_receipt(setup, f"{name}-receipt-key-1", code)
    setup.close()
    return db, code, retailer_a, retailer_b


class _FastGateway:
    """Local gateway double that always succeeds. Concurrent writers still serialise on the write lock."""

    def charge(self, *, amount_paise, currency, attempt_key):
        return GatewayResult(simulated_reference=f"SIM-{attempt_key[:8].upper()}")


def _attempt(db, code, retailer_id, key):
    conn = connect(db)
    try:
        return initiate_payment(conn, retailer_id=retailer_id, batch_code=code, idempotency_key=key, gateway=_FastGateway())
    except PaymentNotAllowedError as exc:
        return exc
    finally:
        conn.close()


def test_concurrent_payments_from_two_retailers_create_exactly_one_success(tmp_path):
    db, code, retailer_a, retailer_b = _setup_received(tmp_path, "race")
    jobs = [(retailer_a, "race-attempt-a-01"), (retailer_b, "race-attempt-b-01")] * 3
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda job: _attempt(db, code, job[0], job[1] + str(uuid.uuid4())[:8]), jobs))

    successes = [r for r in results if isinstance(r, tuple) and r[1] is True]
    refusals = [r for r in results if isinstance(r, PaymentNotAllowedError)]
    assert len(successes) == 1
    assert len(refusals) == len(jobs) - 1
    assert _scalar(db, "SELECT COUNT(*) FROM payments WHERE status = 'PAID'") == 1
    assert _scalar(db, "SELECT COUNT(*) FROM supply_chain_events WHERE event_type = 'PAYMENT_COMPLETED'") == 1
    completed_blocks = _scalar(
        db,
        "SELECT COUNT(*) FROM ledger_blocks l JOIN supply_chain_events e ON e.id = l.event_id WHERE e.event_type = 'PAYMENT_COMPLETED'",
    )
    assert completed_blocks == 1


def test_concurrent_requests_with_one_key_create_one_payment(tmp_path):
    db, code, retailer_a, _retailer_b = _setup_received(tmp_path, "samekey")
    key = "same-key-payment-01"
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _i: _attempt(db, code, retailer_a, key), range(4)))
    payments = [r for r in results if isinstance(r, tuple)]
    assert len(payments) == 4
    assert len({payment["payment_id"] for payment, _created in payments}) == 1
    assert sum(1 for _payment, created in payments if created) == 1
    assert _scalar(db, "SELECT COUNT(*) FROM payments") == 1
    assert _scalar(db, "SELECT COUNT(*) FROM supply_chain_events WHERE event_type = 'PAYMENT_COMPLETED'") == 1


# --- Ledger --------------------------------------------------------------------------------------


def test_payment_event_and_block_link_to_the_batch_and_the_previous_block(client, db_path):
    batch = _received_batch(client)
    payment = _pay(client, batch["batch_id"]).get_json()["payment"]
    conn = sqlite3.connect(db_path)
    row = conn.execute(
        "SELECT l.block_index, l.previous_hash, l.event_payload FROM ledger_blocks l "
        "JOIN supply_chain_events e ON e.id = l.event_id WHERE e.event_type = 'PAYMENT_COMPLETED'"
    ).fetchone()
    previous = conn.execute("SELECT block_hash FROM ledger_blocks WHERE block_index = ?", (row[0] - 1,)).fetchone()
    conn.close()
    data = json.loads(row[2])
    assert data["batch_id"] == batch["batch_id"]
    assert data["payment_id"] == payment["payment_id"]
    assert data["amount_paise"] == EXPECTED_TOTAL_PAISE
    assert data["currency"] == "INR"
    assert data["simulated_reference"] == payment["simulated_reference"]
    assert data["payer_role"] == "retailer" and data["recipient_role"] == "farmer"
    assert "user" not in row[2].lower() and "password" not in row[2].lower()
    assert row[1] == previous[0]


def test_ledger_stays_valid_and_history_blocks_are_unchanged_after_payment(client, db_path):
    batch = _received_batch(client)
    before = _ledger_blocks(db_path)
    _pay(client, batch["batch_id"])
    after = _ledger_blocks(db_path)
    assert after[: len(before)] == before
    assert len(after) == len(before) + 1

    conn = connect(db_path)
    result = verify_ledger(conn)
    conn.close()
    assert result["result"] == "valid"


def test_verification_is_read_only_and_detects_a_tampered_payment_block(client, db_path):
    batch = _received_batch(client)
    _pay(client, batch["batch_id"])
    conn = connect(db_path)
    blocks_before = _scalar(db_path, "SELECT COUNT(*) FROM ledger_blocks")
    assert verify_ledger(conn)["result"] == "valid"
    conn.close()
    assert _scalar(db_path, "SELECT COUNT(*) FROM ledger_blocks") == blocks_before

    _run(
        db_path,
        "UPDATE ledger_blocks SET event_payload = REPLACE(event_payload, '\"amount_paise\":250000', '\"amount_paise\":1') "
        "WHERE event_id IN (SELECT id FROM supply_chain_events WHERE event_type = 'PAYMENT_COMPLETED')",
    )
    conn = connect(db_path)
    result = verify_ledger(conn)
    conn.close()
    assert result["result"] == "invalid"


# --- Public tracking and history ---------------------------------------------------------------


def test_public_tracking_never_shows_payment_details(client):
    batch = _received_batch(client)
    _pay(client, batch["batch_id"])
    client.delete("/api/session")
    body = client.get(f"/api/tracking/{batch['batch_id']}").get_json()
    text = json.dumps(body)
    assert "PAYMENT" not in text
    assert "SIM-" not in text
    assert "250000" not in text
    assert "Payment" not in text


def test_authenticated_history_shows_the_simulated_payment_milestone(client):
    batch = _received_batch(client)
    _pay(client, batch["batch_id"])
    _sign_in_as(client, "farmer")
    events = client.get(f"/api/history/{batch['batch_id']}").get_json()["events"]
    labels = [event["label"] for event in events]
    assert "Payment (simulated)" in labels
    assert labels.index("Receipt") < labels.index("Payment (simulated)")
