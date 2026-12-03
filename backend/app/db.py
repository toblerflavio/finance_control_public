"""SQLite storage. One file, no server. Amounts are stored as signed integer cents
(negative = money leaving you, positive = money coming in)."""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "finance.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id    INTEGER PRIMARY KEY,
    name  TEXT NOT NULL UNIQUE,
    kind  TEXT NOT NULL CHECK (kind IN ('bank', 'card'))
);

-- kind decides how a category counts in totals:
--   expense  -> spending        income -> income
--   savings  -> money put aside (not spending)
--   transfer -> moves between your own accounts (ignored in totals)
CREATE TABLE IF NOT EXISTS categories (
    id    INTEGER PRIMARY KEY,
    name  TEXT NOT NULL UNIQUE,
    kind  TEXT NOT NULL CHECK (kind IN ('expense', 'income', 'savings', 'transfer'))
);

CREATE TABLE IF NOT EXISTS rules (
    id          INTEGER PRIMARY KEY,
    pattern     TEXT NOT NULL,
    match_type  TEXT NOT NULL DEFAULT 'contains' CHECK (match_type IN ('contains', 'regex', 'merchant')),
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    priority    INTEGER NOT NULL DEFAULT 0,
    source      TEXT NOT NULL DEFAULT 'user' CHECK (source IN ('default', 'user')),
    -- optional amount limits (size of the amount in cents, sign ignored): min inclusive, max exclusive
    amount_min_cents INTEGER,
    amount_max_cents INTEGER
);

CREATE TABLE IF NOT EXISTS imports (
    id          INTEGER PRIMARY KEY,
    filename    TEXT NOT NULL,
    format      TEXT NOT NULL,
    account_id  INTEGER NOT NULL REFERENCES accounts(id),
    imported_at TEXT NOT NULL DEFAULT (datetime('now')),
    rows_new    INTEGER NOT NULL,
    rows_dup    INTEGER NOT NULL,
    rows_skip   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS transactions (
    id                   INTEGER PRIMARY KEY,
    account_id           INTEGER NOT NULL REFERENCES accounts(id),
    import_id            INTEGER REFERENCES imports(id) ON DELETE CASCADE,
    external_id          TEXT NOT NULL,
    date                 TEXT NOT NULL,          -- ISO yyyy-mm-dd, when the money moved
    booking_date         TEXT,
    amount_cents         INTEGER NOT NULL,       -- signed, in the main currency (what all pages use)
    currency             TEXT NOT NULL DEFAULT 'CHF',  -- the account's currency
    account_amount_cents INTEGER,                -- signed, what really moved on the account, in `currency`
    fx_pending           INTEGER NOT NULL DEFAULT 0,  -- 1: no exchange rate yet, amount_cents is unconverted
    orig_amount_cents    INTEGER,
    orig_currency        TEXT,
    raw_text             TEXT NOT NULL,
    merchant             TEXT NOT NULL,
    tx_type              TEXT NOT NULL,          -- card, twint, p2p_out, p2p_in, payment, ...
    category_id          INTEGER REFERENCES categories(id) ON DELETE SET NULL,
    category_source      TEXT CHECK (category_source IN ('rule', 'manual')),
    note                 TEXT,
    company              TEXT CHECK (company IN ('alone', 'friends')),  -- eating out: alone or with friends
    UNIQUE (account_id, external_id)
);
CREATE INDEX IF NOT EXISTS ix_tx_date ON transactions(date);
CREATE INDEX IF NOT EXISTS ix_tx_merchant ON transactions(merchant);

-- TWINT repayments from friends linked to the meal they pay back (Eating page).
CREATE TABLE IF NOT EXISTS meal_repayments (
    repayment_id INTEGER PRIMARY KEY REFERENCES transactions(id) ON DELETE CASCADE,
    meal_id      INTEGER NOT NULL REFERENCES transactions(id) ON DELETE CASCADE
);

-- formats you set up for other banks' / cards' CSV files, recognised by their header row
CREATE TABLE IF NOT EXISTS csv_profiles (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE,
    signature  TEXT NOT NULL,
    config     TEXT NOT NULL,           -- JSON, see csvmap.py
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- daily ECB exchange rates: units of `currency` per 1 EUR (see fx.py)
CREATE TABLE IF NOT EXISTS fx_rates (
    date     TEXT NOT NULL,
    currency TEXT NOT NULL,
    per_eur  REAL NOT NULL,
    PRIMARY KEY (date, currency)
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- Names you give your own accounts (savings account, pillar 3a, ...) on the Savings page.
CREATE TABLE IF NOT EXISTS own_accounts (
    iban  TEXT PRIMARY KEY,
    label TEXT NOT NULL
);

-- Your decisions on the Recurring page. Matched to detected items by merchant,
-- frequency and a similar amount, so price changes / FX noise don't lose them.
CREATE TABLE IF NOT EXISTS recurring_marks (
    id         INTEGER PRIMARY KEY,
    merchant   TEXT NOT NULL,
    frequency  TEXT NOT NULL,
    amount     REAL NOT NULL,             -- amount of one charge when you decided
    status     TEXT NOT NULL CHECK (status IN ('known', 'ignored', 'cancelled')),
    marked_at  TEXT NOT NULL              -- yyyy-mm-dd; for 'cancelled' the cancellation date
);
"""


def _migrate(conn: sqlite3.Connection) -> None:
    # v1 stored decisions as "merchant|frequency|rounded amount" keys
    old = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'recurring_status'").fetchone()
    if old:
        for r in conn.execute("SELECT key, status FROM recurring_status").fetchall():
            merchant, frequency, amount = r["key"].rsplit("|", 2)
            conn.execute(
                "INSERT INTO recurring_marks(merchant, frequency, amount, status, marked_at) VALUES (?, ?, ?, ?, date('now'))",
                (merchant, frequency, float(amount), r["status"]),
            )
        conn.execute("DROP TABLE recurring_status")

    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version < 2:
        _merge_internal_transfer_into_savings(conn)
        conn.execute("PRAGMA user_version = 2")
    if version < 3:
        _split_haeschcash(conn)
        conn.execute("PRAGMA user_version = 3")
    if version < 4:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(transactions)")}
        if "company" not in cols:
            conn.execute(
                "ALTER TABLE transactions ADD COLUMN company TEXT CHECK (company IN ('alone', 'friends'))"
            )
        conn.execute("PRAGMA user_version = 4")
    if version < 5:
        _name_youtube_premium(conn)
        conn.execute("PRAGMA user_version = 5")
    if version < 6:
        # v6: currencies. Until now everything was CHF: the account amount is the amount.
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(transactions)")}
        if "account_amount_cents" not in cols:
            conn.execute("ALTER TABLE transactions ADD COLUMN account_amount_cents INTEGER")
        if "fx_pending" not in cols:
            conn.execute("ALTER TABLE transactions ADD COLUMN fx_pending INTEGER NOT NULL DEFAULT 0")
        conn.execute("UPDATE transactions SET account_amount_cents = amount_cents WHERE account_amount_cents IS NULL")
        conn.execute("PRAGMA user_version = 6")
    if version < 7:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(rules)")}
        for col in ("amount_min_cents", "amount_max_cents"):
            if col not in cols:
                conn.execute(f"ALTER TABLE rules ADD COLUMN {col} INTEGER")
        _unify_merchant_spellings(conn)
        conn.execute("PRAGMA user_version = 7")


def _unify_merchant_spellings(conn: sqlite3.Connection) -> None:
    """v7: one spelling per merchant. Names that were title-cased from ALL CAPS get the better
    casing ("Serafe Ag" -> "Serafe AG"), and spellings that differ only in capital letters
    are merged ("Streamflix" -> "StreamFlix")."""
    from collections import Counter

    from .normalize import preferred_spelling, smart_title

    counts = Counter({r[0]: r[1] for r in conn.execute("SELECT merchant, COUNT(*) FROM transactions GROUP BY merchant")})

    def recased(m: str) -> str:
        better = smart_title(m.upper())
        return better if m == m.title() and better != m else m

    groups: dict[str, Counter] = {}
    for m, n in counts.items():
        groups.setdefault(recased(m).lower(), Counter())[recased(m)] += n
    for m in counts:
        target = preferred_spelling(groups[recased(m).lower()])
        if target == m:
            continue
        conn.execute("UPDATE transactions SET merchant = ? WHERE merchant = ?", (target, m))
        conn.execute("UPDATE recurring_marks SET merchant = ? WHERE merchant = ?", (target, m))
    # decisions that became exact duplicates through the merge
    conn.execute(
        """DELETE FROM recurring_marks WHERE id NOT IN (
               SELECT MIN(id) FROM recurring_marks GROUP BY merchant, frequency, amount, status)"""
    )


def _name_youtube_premium(conn: sqlite3.Connection) -> None:
    """v5: card payments booked as "GOOGLE *YouTubePremium" were called "YouTube"."""
    cur = conn.execute(
        """UPDATE transactions SET merchant = 'YouTube Premium'
           WHERE merchant = 'YouTube' AND (lower(raw_text) LIKE '%youtubepremium%' OR lower(raw_text) LIKE '%youtube premium%')"""
    )
    if cur.rowcount:
        # your "known"/"cancelled" decision on the Premium subscription follows it
        conn.execute(
            """UPDATE recurring_marks SET merchant = 'YouTube Premium'
               WHERE merchant = 'YouTube' AND amount BETWEEN 12 AND 30
                 AND NOT EXISTS (SELECT 1 FROM recurring_marks WHERE merchant = 'YouTube Premium')"""
        )


def _split_haeschcash(conn: sqlite3.Connection) -> None:
    """v3: 'HäschCash (savings goal)' becomes round-up / Saldomanager / special event."""
    from .parsers import haeschcash_merchant

    old = "HäschCash (savings goal)"
    rows = conn.execute("SELECT id, raw_text FROM transactions WHERE merchant = ?", (old,)).fetchall()
    new_names = set()
    for r in rows:
        name = haeschcash_merchant(r["raw_text"])
        new_names.add(name)
        conn.execute("UPDATE transactions SET merchant = ? WHERE id = ?", (name, r["id"]))
    for rule in conn.execute("SELECT * FROM rules WHERE match_type = 'merchant' AND pattern = ?", (old,)).fetchall():
        for name in new_names:
            conn.execute(
                "INSERT INTO rules(pattern, match_type, category_id, priority, source) VALUES (?, 'merchant', ?, ?, ?)",
                (name, rule["category_id"], rule["priority"], rule["source"]),
            )
        conn.execute("DELETE FROM rules WHERE id = ?", (rule["id"],))


def _merge_internal_transfer_into_savings(conn: sqlite3.Connection) -> None:
    """v2: transfers between own accounts are savings (savings account, pillar 3a), not a neutral transfer."""
    old = conn.execute("SELECT id FROM categories WHERE name = 'Internal Transfer'").fetchone()
    if not old:
        return
    target = conn.execute(
        "SELECT id FROM categories WHERE name = 'Savings & Pension' UNION ALL "
        "SELECT id FROM categories WHERE kind = 'savings' LIMIT 1"
    ).fetchone()
    target_id = target["id"] if target else conn.execute(
        "INSERT INTO categories(name, kind) VALUES ('Savings & Pension', 'savings')"
    ).lastrowid
    conn.execute("UPDATE transactions SET category_id = ? WHERE category_id = ?", (target_id, old["id"]))
    conn.execute("UPDATE rules SET category_id = ? WHERE category_id = ?", (target_id, old["id"]))
    conn.execute("DELETE FROM categories WHERE id = ?", (old["id"],))


def db_path() -> Path:
    return Path(os.environ.get("FINANCE_DB", DEFAULT_DB))


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def session():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    from .defaults import seed_defaults

    with session() as conn:
        conn.executescript(SCHEMA)
        _migrate(conn)
        seed_defaults(conn)


# what "delete all data" removes; the order respects the foreign keys
DATA_TABLES = ["meal_repayments", "recurring_marks", "transactions", "imports", "own_accounts", "accounts", "fx_rates"]
# with everything=True also your setup, which then goes back to the defaults
SETUP_TABLES = ["rules", "categories", "csv_profiles", "settings"]


def reset_data(everything: bool = False) -> None:
    """Deletes all imported data (and with everything=True also categories, rules, saved CSV formats
    and settings), then shrinks the file so the deleted rows aren't left behind in it."""
    from .defaults import seed_defaults

    with session() as conn:
        for table in DATA_TABLES + (SETUP_TABLES if everything else []):
            conn.execute(f"DELETE FROM {table}")
        seed_defaults(conn)
    conn = connect()
    try:
        conn.execute("VACUUM")
    finally:
        conn.close()


def get_setting(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_setting(conn: sqlite3.Connection, key: str, value: str | None) -> None:
    if value is None or value == "":
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))
    else:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
