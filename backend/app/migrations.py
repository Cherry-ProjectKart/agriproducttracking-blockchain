"""Schema upgrades for databases created by earlier stories.

schema.sql uses CREATE TABLE IF NOT EXISTS, so it cannot change a table that already
exists. SQLite also cannot drop a NOT NULL constraint in place. When product_batches still
has the BPT-002 definition, it is rebuilt in two steps around the schema script:

1. retire_outdated_product_batches(): before schema.sql runs, rename the old table to
   product_batches_legacy with foreign keys off, so supply_chain_events keeps referring to
   the name "product_batches" and does not follow the renamed table.
2. complete_product_batches_upgrade(): after schema.sql has created the new table, copy
   every row (ids unchanged), check foreign keys, then drop the legacy table.

Both steps are idempotent, and an interrupted upgrade finishes on the next run. Other tables
and their rows are never touched.
"""

import sqlite3

from app.services.batch_identifiers import assign_batch_id

LEGACY_PRODUCT_BATCHES = "product_batches_legacy"
PRODUCT_BATCHES_INDEXES = ("idx_product_batches_created_by", "idx_product_batches_status")
_COPIED_COLUMNS = (
    "id",
    "batch_code",
    "product_name",
    "description",
    "quantity",
    "unit",
    "origin",
    "harvest_date",
    "current_status",
    "created_by",
    "created_at",
)


class MigrationError(RuntimeError):
    """Raised when an upgrade cannot be completed safely; the database is left unchanged."""


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone()
    return row is not None


def _product_batches_is_current(conn: sqlite3.Connection) -> bool:
    # PRAGMA table_info rows: (cid, name, type, notnull, dflt_value, pk). Read by position so this
    # works whatever row_factory the connection uses.
    columns = {row[1]: row for row in conn.execute("PRAGMA table_info(product_batches)")}
    return "client_request_id" in columns and columns["batch_code"][3] == 0


def retire_outdated_product_batches(conn: sqlite3.Connection) -> None:
    """Step 1: move an outdated product_batches table aside so schema.sql can create the new one."""
    if not _table_exists(conn, "product_batches") or _product_batches_is_current(conn):
        return
    if _table_exists(conn, LEGACY_PRODUCT_BATCHES):
        raise MigrationError("A previous product_batches upgrade is incomplete; inspect the database.")

    # SQLite rewrites child foreign keys on RENAME unless foreign_keys is OFF and
    # legacy_alter_table is ON. The pragma is a no-op inside a transaction, so commit first.
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("PRAGMA legacy_alter_table = ON")
    try:
        for index in PRODUCT_BATCHES_INDEXES:
            conn.execute(f"DROP INDEX IF EXISTS {index}")
        conn.execute(f"ALTER TABLE product_batches RENAME TO {LEGACY_PRODUCT_BATCHES}")
        conn.commit()
    finally:
        conn.execute("PRAGMA legacy_alter_table = OFF")
        conn.execute("PRAGMA foreign_keys = ON")


def complete_product_batches_upgrade(conn: sqlite3.Connection) -> None:
    """Step 2: copy rows from the legacy table into the new product_batches and drop the legacy table."""
    if not _table_exists(conn, LEGACY_PRODUCT_BATCHES):
        return
    if not _table_exists(conn, "product_batches"):
        raise MigrationError("product_batches is missing; schema.sql must run before this step.")

    columns = ", ".join(_COPIED_COLUMNS)
    conn.execute(
        f"INSERT INTO product_batches ({columns}) SELECT {columns} FROM {LEGACY_PRODUCT_BATCHES}"
    )
    violations = conn.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        conn.rollback()
        raise MigrationError("Foreign key check failed during product_batches upgrade; no changes kept.")

    conn.execute(f"DROP TABLE {LEGACY_PRODUCT_BATCHES}")
    conn.commit()


def ensure_ledger_event_reference(conn: sqlite3.Connection) -> None:
    """Add ledger_blocks.event_id and its UNIQUE index (BPT-005). Safe to run repeatedly.

    A block may not reference the same supply-chain event twice. For databases created before
    this story, the column is added with ALTER TABLE, because CREATE TABLE IF NOT EXISTS
    does not change an existing table.
    """
    columns = {row[1] for row in conn.execute("PRAGMA table_info(ledger_blocks)")}
    if "event_id" not in columns:
        conn.execute(
            "ALTER TABLE ledger_blocks ADD COLUMN event_id INTEGER REFERENCES supply_chain_events (id) ON DELETE RESTRICT"
        )
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_ledger_blocks_event_id ON ledger_blocks (event_id)")
    conn.commit()


def ensure_event_request_key(conn: sqlite3.Connection) -> None:
    """Add supply_chain_events.client_request_id and its UNIQUE index (BPT-006). Safe to run repeatedly.

    A shipment request with a repeated Idempotency-Key must not create a second event. Existing
    events keep NULL here: only requests made through the shipment endpoint set a key.
    """
    columns = {row[1] for row in conn.execute("PRAGMA table_info(supply_chain_events)")}
    if "client_request_id" not in columns:
        conn.execute("ALTER TABLE supply_chain_events ADD COLUMN client_request_id TEXT")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_supply_chain_events_request_key ON supply_chain_events (client_request_id)"
    )
    conn.commit()


def backfill_batch_ids(conn: sqlite3.Connection) -> list[str]:
    """Step 3: give every batch that has no batch ID a unique one (US-03).

    Batches that already have an ID are not changed. Events and other rows are not touched.
    All assignments commit together, or none do. Returns the IDs that were assigned.
    """
    pending = [row[0] for row in conn.execute("SELECT id FROM product_batches WHERE batch_code IS NULL ORDER BY id")]
    if not pending:
        return []
    try:
        assigned = [assign_batch_id(conn, batch_row_id) for batch_row_id in pending]
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return assigned


# Columns added to users by BPT-101 (accounts) and BPT-104 (grid_density preference). Each is added only when missing.
_USER_ACCOUNT_COLUMNS = (
    ("password_hash", "TEXT"),
    ("status", "TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled'))"),
    ("updated_at", "TEXT"),
    ("grid_density", "TEXT NOT NULL DEFAULT 'comfortable' CHECK (grid_density IN ('comfortable', 'compact'))"),
)


def ensure_user_account_columns(conn: sqlite3.Connection) -> list[str]:
    """Add password_hash, status and updated_at to users when an older database lacks them (BPT-101).

    Existing rows keep their values; password_hash stays NULL until the account gets a password.
    Safe to run repeatedly. Returns the names of the columns that were added.
    """
    existing = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
    added = []
    for name, definition in _USER_ACCOUNT_COLUMNS:
        if name not in existing:
            conn.execute(f"ALTER TABLE users ADD COLUMN {name} {definition}")
            added.append(name)
    conn.commit()
    return added


def ensure_batch_price_column(conn: sqlite3.Connection) -> bool:
    """Add product_batches.unit_price_paise to databases created before pricing (BPT-113).

    The column is nullable and existing rows keep NULL. An existing batch is never given an invented
    price, so it stays unpayable until a price exists. Safe to run repeatedly. Returns True when added.
    """
    columns = {row[1] for row in conn.execute("PRAGMA table_info(product_batches)")}
    if "unit_price_paise" in columns:
        return False
    conn.execute(
        "ALTER TABLE product_batches ADD COLUMN unit_price_paise INTEGER "
        "CHECK (unit_price_paise IS NULL OR (unit_price_paise > 0 AND unit_price_paise <= 100000000))"
    )
    conn.commit()
    return True
