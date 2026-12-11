"""Agreed unit price for product batches (BPT-113): validation, exact arithmetic, persistence and immutability."""

import json
import sqlite3
import uuid

import pytest

from app.db import connect, init_db
from app.migrations import ensure_batch_price_column
from app.services import money
from app.services.batch_service import validate_batch_input
from app.services.ledger_service import registration_event_data

from tests.auth_helpers import sign_in

VALID = {
    "product_name": "Tomatoes",
    "description": "Vine-ripened.",
    "quantity": 100,
    "unit": "kg",
    "origin": "Green Valley Farm",
    "harvest_date": "2026-10-15",
    "unit_price": "25",
}


def _key():
    return str(uuid.uuid4())


def _post_batch(client, **changes):
    body = dict(VALID, **changes)
    return client.post("/api/batches", json=body, headers={"Idempotency-Key": _key()})


# --- Pure money rules -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "paise"),
    [("25", 2500), ("25.5", 2550), ("25.50", 2550), ("0.01", 1), ("1000000", 100_000_000)],
)
def test_valid_prices_convert_to_exact_paise(text, paise):
    assert money.parse_unit_price_paise(text) == paise


@pytest.mark.parametrize(
    "value",
    ["0", "0.00", "-5", "-0.01", "abc", "", "25.123", "1e3", "1,000", "1000000.01", "10000001", 0, -3, 25.1, True, None],
)
def test_invalid_prices_are_rejected(value):
    with pytest.raises(money.MoneyError):
        money.parse_unit_price_paise(value)


def test_total_is_exact_integer_paise_for_the_example():
    # 100 kg at Rs 25 per kg is Rs 2,500, which is 250000 paise.
    assert money.total_paise(100, 2500) == 250000


def test_decimal_quantities_are_exact_and_avoid_float_drift():
    # 0.1 + 0.2 style drift must not appear: 0.3 kg at 33.33 rupees is 999.9 paise, not whole, so it is refused.
    assert money.total_paise(12.5, 2550) == 31875
    with pytest.raises(money.MoneyError):
        money.total_paise(0.3, 3333)


def test_a_total_that_is_not_whole_paise_is_refused():
    with pytest.raises(money.MoneyError):
        money.total_paise(0.333, 1)


# --- Batch validation ------------------------------------------------------------------------


def test_registration_requires_a_price():
    body = {key: value for key, value in VALID.items() if key != "unit_price"}
    from app.services.batch_service import BatchValidationError

    with pytest.raises(BatchValidationError) as caught:
        validate_batch_input(body)
    assert caught.value.details == {"unit_price": "Price per unit is required."}


def test_validation_rejects_a_price_whose_total_is_not_whole_paise():
    from app.services.batch_service import BatchValidationError

    with pytest.raises(BatchValidationError) as caught:
        validate_batch_input(dict(VALID, quantity="0.333", unit_price="0.01"))
    assert "unit_price" in caught.value.details


# --- API ------------------------------------------------------------------------------------


def test_new_batch_accepts_a_valid_price_and_returns_the_total(client):
    assert sign_in(client, "farmer").status_code == 200
    response = _post_batch(client, unit_price="25.50")
    assert response.status_code == 201
    batch = response.get_json()["batch"]
    assert batch["unit_price_paise"] == 2550
    assert batch["total_value_paise"] == 255000  # 100 kg x Rs 25.50


@pytest.mark.parametrize("price", ["0", "-1", "abc", "25.123", 25.5, "1000000.01"])
def test_invalid_prices_are_rejected_by_the_api(client, price):
    assert sign_in(client, "farmer").status_code == 200
    response = _post_batch(client, unit_price=price)
    assert response.status_code == 400
    assert "unit_price" in response.get_json()["error"]["details"]


def test_price_is_recorded_in_the_registration_ledger_event(client, db_path):
    assert sign_in(client, "farmer").status_code == 200
    batch = _post_batch(client, unit_price="25").get_json()["batch"]
    conn = sqlite3.connect(db_path)
    try:
        payload = conn.execute(
            "SELECT b.event_payload FROM ledger_blocks b JOIN supply_chain_events e ON e.id = b.event_id "
            "WHERE e.event_type = 'PRODUCT_REGISTERED' AND json_extract(b.event_payload, '$.batch_id') = ?",
            (batch["batch_id"],),
        ).fetchone()[0]
    finally:
        conn.close()
    data = json.loads(payload)
    assert data["unit_price_paise"] == 2500
    assert data["currency"] == "INR"


def test_price_cannot_be_changed_after_registration(client):
    assert sign_in(client, "farmer").status_code == 200
    batch = _post_batch(client).get_json()["batch"]
    for field, value in (("unit_price", "30"), ("unit_price_paise", 3000)):
        response = client.patch(f"/api/batches/{batch['id']}", json={field: value})
        assert response.status_code == 400
        assert field in response.get_json()["error"]["details"]


def test_existing_batch_without_a_price_stays_valid_and_unpriced(client, db_path):
    assert sign_in(client, "farmer").status_code == 200
    batch = _post_batch(client).get_json()["batch"]
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE product_batches SET unit_price_paise = NULL WHERE batch_code = ?", (batch["batch_id"],))
    conn.commit()
    conn.close()

    response = client.get(f"/api/batches/by-batch-id/{batch['batch_id']}")
    assert response.status_code == 200
    legacy = response.get_json()["batch"]
    assert legacy["unit_price_paise"] is None
    assert legacy["total_value_paise"] is None


def test_price_migration_adds_a_nullable_column_and_is_idempotent(tmp_path):
    conn = connect(str(tmp_path / "old.db"))
    conn.execute("CREATE TABLE product_batches (id INTEGER PRIMARY KEY, quantity REAL)")
    conn.execute("INSERT INTO product_batches (quantity) VALUES (5)")
    conn.commit()
    assert ensure_batch_price_column(conn) is True
    assert ensure_batch_price_column(conn) is False
    row = conn.execute("SELECT quantity, unit_price_paise FROM product_batches").fetchone()
    assert tuple(row) == (5, None)
    conn.close()


def test_registration_event_data_omits_price_for_unpriced_batches():
    data = registration_event_data(
        event_id=1,
        batch_id="PB-7K2M-9QXD",
        product={"product_name": "Rice", "quantity": 2.0, "unit": "kg", "origin": "Farm", "harvest_date": "2026-01-01"},
    )
    assert "unit_price_paise" not in data
    assert "currency" not in data
