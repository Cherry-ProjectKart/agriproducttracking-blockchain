"""End-to-end simulated payment journey (BPT-113), on an isolated temporary database.

Fictional sample data only. Every step goes through the HTTP API, as the browser would. No payment provider
is connected and no real money is involved.
"""

import json
import sqlite3
import uuid

from app.models.payment import SIMULATED_NOTICE
from app.services.ledger_verification import verify_ledger
from app.db import connect

from tests.auth_helpers import sign_in


def _key():
    return str(uuid.uuid4())


def _as(client, role):
    response = sign_in(client, role)
    assert response.status_code == 200, role


def test_product_to_simulated_payment_journey(client, db_path):
    # 1-2. Farmer signs in and registers a batch with quantity and price (fictional sample product).
    _as(client, "farmer")
    registered = client.post(
        "/api/batches",
        json={
            "product_name": "Sample Tomatoes",
            "description": "Fictional demonstration product.",
            "quantity": 100,
            "unit": "kg",
            "unit_price": "25.00",
            "origin": "Sample Valley Farm",
            "harvest_date": "2026-10-15",
        },
        headers={"Idempotency-Key": _key()},
    )
    assert registered.status_code == 201
    batch = registered.get_json()["batch"]
    batch_id = batch["batch_id"]
    assert batch["unit_price_paise"] == 2500
    assert batch["total_value_paise"] == 250000  # Rs 2,500.00 for 100 kg at Rs 25.00

    # 3-4. Distributor records the shipment lifecycle to delivery.
    _as(client, "distributor")
    for status in ("Shipped", "In Transit", "Delivered to Retailer"):
        response = client.post(
            "/api/shipments",
            json={"batch_id": batch_id, "status": status},
            headers={"Idempotency-Key": _key()},
        )
        assert response.status_code == 201, status

    # 5-6. Retailer signs in and confirms receipt. The batch then appears in Payments Due.
    _as(client, "retailer")
    assert client.post("/api/receipts", json={"batch_id": batch_id}, headers={"Idempotency-Key": _key()}).status_code == 201
    due = {item["batch_id"]: item for item in client.get("/api/payments/due").get_json()["batches"]}
    assert due[batch_id]["payment_state"] == "PAYMENT_DUE"

    # 7-8. Payment summary: the server-calculated total and the farmer recipient shown to the retailer.
    assert due[batch_id]["total_paise"] == 250000
    assert due[batch_id]["farmer_name"]

    # 9-10. Retailer confirms the simulated payment. Payment is marked Paid only after the backend confirms it.
    paid = client.post("/api/payments", json={"batch_id": batch_id}, headers={"Idempotency-Key": _key()})
    assert paid.status_code == 201
    payment = paid.get_json()["payment"]
    assert payment["status"] == "PAID"
    assert payment["notice"] == SIMULATED_NOTICE

    # 11. The transaction reference is present and simulated.
    assert payment["simulated_reference"].startswith("SIM-")

    # 12. A payment event and its ledger block are recorded.
    conn = sqlite3.connect(db_path)
    completed = conn.execute(
        "SELECT COUNT(*) FROM supply_chain_events WHERE event_type = 'PAYMENT_COMPLETED' AND batch_id = "
        "(SELECT id FROM product_batches WHERE batch_code = ?)",
        (batch_id,),
    ).fetchone()[0]
    blocks = conn.execute(
        "SELECT COUNT(*) FROM ledger_blocks l JOIN supply_chain_events e ON e.id = l.event_id WHERE e.event_type = 'PAYMENT_COMPLETED'"
    ).fetchone()[0]
    conn.close()
    assert completed == 1
    assert blocks == 1

    # 13-14. Farmer signs in and sees the incoming payment with the total.
    _as(client, "farmer")
    incoming = client.get("/api/payments/received").get_json()
    assert incoming["summary"]["paid_count"] == 1
    assert incoming["summary"]["total_received_paise"] == 250000
    assert [p["batch_id"] for p in incoming["payments"]] == [batch_id]

    # 15-16. A duplicate payment attempt is refused by the retailer's next request.
    _as(client, "retailer")
    duplicate = client.post("/api/payments", json={"batch_id": batch_id}, headers={"Idempotency-Key": _key()})
    assert duplicate.status_code == 409
    assert _count(db_path, "SELECT COUNT(*) FROM payments WHERE status = 'PAID'") == 1

    # 17. The ledger remains valid after the payment.
    conn = connect(db_path)
    result = verify_ledger(conn)
    conn.close()
    assert result["result"] == "valid"

    # 18. Public tracking stays read-only and shows no payment details.
    client.delete("/api/session")
    tracking = client.get(f"/api/tracking/{batch_id}")
    assert tracking.status_code == 200
    text = json.dumps(tracking.get_json())
    assert "PAYMENT" not in text
    assert "SIM-" not in text
    assert client.post(f"/api/tracking/{batch_id}", json={}).status_code == 405


def _count(db_path, sql):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(sql).fetchone()[0]
    finally:
        conn.close()
