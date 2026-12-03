import sqlite3

from .categorize import categorize, load_rules, recategorize_all
from . import csvmap, fx
from .parsers import ACCOUNT_FOR_FORMAT, ImportFormatError, ParsedTx, ParseResult, decode, parse


class NeedsMapping(Exception):
    """A CSV the app doesn't know yet: the Import page asks which column is what."""

    def __init__(self, preview: dict):
        super().__init__("Unknown format")
        self.preview = preview


def ensure_account(conn: sqlite3.Connection, name: str, kind: str) -> int:
    conn.execute("INSERT OR IGNORE INTO accounts(name, kind) VALUES (?, ?)", (name, kind))
    return conn.execute("SELECT id FROM accounts WHERE name = ?", (name,)).fetchone()["id"]


def import_file(conn: sqlite3.Connection, filename: str, content: bytes) -> dict:
    try:
        result = parse(content)
        account_name, account_kind = ACCOUNT_FOR_FORMAT[result.format]
    except ImportFormatError:
        result, account_name, account_kind = _parse_mapped(conn, content)
    account_id = ensure_account(conn, account_name, account_kind)
    cur = conn.execute(
        "INSERT INTO imports(filename, format, account_id, rows_new, rows_dup, rows_skip) VALUES (?, ?, ?, 0, 0, ?)",
        (filename, result.format, account_id, result.skipped),
    )
    import_id = cur.lastrowid
    rules = load_rules(conn)
    # one spelling per merchant: a name that only differs in capital letters joins the existing one
    spelling = {r[0].lower(): r[0] for r in conn.execute("SELECT DISTINCT merchant FROM transactions")}
    new = dup = 0
    for tx in result.transactions:
        tx.merchant = spelling.setdefault(tx.merchant.lower(), tx.merchant)
        cat = categorize(rules, tx.merchant, tx.raw_text, tx.amount_cents)
        cur = conn.execute(
            """INSERT OR IGNORE INTO transactions
               (account_id, import_id, external_id, date, booking_date, amount_cents, currency, account_amount_cents,
                orig_amount_cents, orig_currency, raw_text, merchant, tx_type, category_id, category_source)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                # amount_cents starts as the account amount; fx converts it below if the currencies differ
                account_id, import_id, tx.external_id, tx.date, tx.booking_date, tx.amount_cents, tx.currency, tx.amount_cents,
                tx.orig_amount_cents, tx.orig_currency, tx.raw_text, tx.merchant, tx.tx_type,
                cat, "rule" if cat else None,
            ),
        )
        if cur.rowcount:
            new += 1
        else:
            dup += 1
    conn.execute("UPDATE imports SET rows_new = ?, rows_dup = ? WHERE id = ?", (new, dup, import_id))
    main = fx.main_currency(conn)
    converted = fx.after_import(conn) if any(t.currency != main for t in result.transactions) else {}
    if converted and any(r.amount_min_cents is not None or r.amount_max_cents is not None for r in rules):
        recategorize_all(conn)  # amount limits are in the main currency: check them again on the converted amounts
    dates = [t.date for t in result.transactions]
    return {
        "import_id": import_id,
        "account": account_name,
        "format": result.format,
        "new": new,
        "duplicates": dup,
        "skipped": result.skipped,
        "date_from": min(dates) if dates else None,
        "date_to": max(dates) if dates else None,
        "currency": result.transactions[0].currency if result.transactions else None,
        **converted,
    }


def _parse_mapped(conn: sqlite3.Connection, content: bytes) -> tuple[ParseResult, str, str]:
    text = decode(content)
    profile = csvmap.find_profile(conn, text)
    if profile is None:
        try:
            raise NeedsMapping(csvmap.preview(text))
        except csvmap.MappingError as e:
            raise ImportFormatError(str(e)) from e
    cfg = profile["config"]
    rows, skipped = csvmap.parse_rows(csvmap.split_rows(text, cfg["delimiter"]), cfg)
    txs = [
        ParsedTx(
            external_id=r["external_id"], date=r["date"], booking_date=None, amount_cents=r["amount_cents"],
            currency=r["currency"], orig_amount_cents=None, orig_currency=None,
            raw_text=r["raw_text"], merchant=r["merchant"], tx_type=r["tx_type"],
        )
        for r in rows
    ]
    return ParseResult(f"csv:{profile['name']}", txs, skipped), cfg["account_name"].strip(), cfg["account_kind"]
