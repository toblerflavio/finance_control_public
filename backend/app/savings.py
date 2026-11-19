"""Savings per year: where money was put aside, what was taken back out and why.

Every transaction in a category of kind 'savings' is a savings movement:
  negative amount -> put in (left the main account towards savings)
  positive amount -> taken out (came back from savings)

Destinations:
  own transfers ("Übertrag auf/von <IBAN>") -> one destination per own account, named on the Savings page
  HäschCash                                 -> round-ups, Saldomanager (balance sweep), special events
  anything else                              -> "Other savings"

A withdrawal counts as "for taxes" when tax payments of at least half its amount were made within
TAX_WINDOW_DAYS of it (each tax payment is used for one withdrawal only). That makes the yearly
"December salary -> savings -> February tax bill" cycle visible as planned rather than as a bad month.
"""

import sqlite3
from collections import defaultdict
from datetime import date

from .parsers import haeschcash_goal, haeschcash_kind, own_account_iban

TAX_CATEGORY = "Taxes & Government"
TAX_WINDOW_DAYS = 7

_HAESCHCASH = {
    "round_up": ("hc:round_up", "HäschCash round-ups", "Card payments rounded up to the next 10 CHF"),
    "sweep": ("hc:sweep", "HäschCash Saldomanager", "Balance above your limit, moved at the start of the month"),
    "special": ("hc:special", "HäschCash special events", "One-off savings events"),
    "other": ("hc:other", "HäschCash", ""),
}


def _labels(conn: sqlite3.Connection) -> dict[str, str]:
    return {r["iban"]: r["label"] for r in conn.execute("SELECT iban, label FROM own_accounts")}


def mask_iban(iban: str) -> str:
    return f"…{iban[-5:-1]} {iban[-1]}" if len(iban) > 5 else iban


def _destination(raw_text: str, tx_type: str, labels: dict[str, str]) -> tuple[str, str, str, str | None]:
    """(key, label, description, goal)"""
    if tx_type == "own_transfer":
        iban = own_account_iban(raw_text)
        if iban:
            return f"acct:{iban}", labels.get(iban) or f"Own account {mask_iban(iban)}", mask_iban(iban), None
    if tx_type == "savings" or "häschcash" in raw_text.lower():
        key, label, desc = _HAESCHCASH[haeschcash_kind(raw_text)]
        return key, label, desc, haeschcash_goal(raw_text)
    return "other", "Other savings", "", None


def _movements(conn: sqlite3.Connection, start: str, end: str) -> list[dict]:
    rows = conn.execute(
        """SELECT t.id, t.date, t.amount_cents, t.raw_text, t.tx_type, t.merchant
           FROM transactions t JOIN categories c ON c.id = t.category_id
           WHERE c.kind = 'savings' AND t.date >= ? AND t.date < ?
           ORDER BY t.date, t.id""",
        (start, end),
    ).fetchall()
    labels = _labels(conn)
    out = []
    for r in rows:
        key, label, desc, goal = _destination(r["raw_text"], r["tx_type"], labels)
        out.append({**dict(r), "key": key, "label": label, "desc": desc, "goal": goal})
    return out


def _tax_payments(conn: sqlite3.Connection, start: str, end: str) -> list[dict]:
    rows = conn.execute(
        """SELECT t.id, t.date, -t.amount_cents AS cents, t.merchant
           FROM transactions t JOIN categories c ON c.id = t.category_id
           WHERE c.name = ? AND t.amount_cents < 0 AND t.date >= date(?, ?) AND t.date < date(?, ?)
           ORDER BY t.date""",
        (TAX_CATEGORY, start, f"-{TAX_WINDOW_DAYS} days", end, f"+{TAX_WINDOW_DAYS} days"),
    ).fetchall()
    return [dict(r) for r in rows]


def withdrawals(conn: sqlite3.Connection, start: str, end: str, movements: list[dict] | None = None) -> list[dict]:
    """Money taken back out of savings in [start, end), each labelled 'taxes' or 'other'."""
    moves = movements if movements is not None else _movements(conn, start, end)
    taxes = _tax_payments(conn, start, end)
    left = {t["id"]: t["cents"] for t in taxes}
    out = []
    # biggest first, so a large tax bill goes to the large withdrawal made for it
    for w in sorted((m for m in moves if m["amount_cents"] > 0), key=lambda m: -m["amount_cents"]):
        wd = date.fromisoformat(w["date"])
        near = [t for t in taxes if abs((date.fromisoformat(t["date"]) - wd).days) <= TAX_WINDOW_DAYS and left[t["id"]] > 0]
        near.sort(key=lambda t: -left[t["id"]])  # largest tax bill first
        available = sum(left[t["id"]] for t in near)
        purpose, used = "other", []
        if available >= w["amount_cents"] / 2:
            purpose, need = "taxes", w["amount_cents"]
            for t in near:
                take = min(left[t["id"]], need)
                if take <= 0:
                    continue
                left[t["id"]] -= take
                need -= take
                used.append({"date": t["date"], "merchant": t["merchant"], "amount": t["cents"] / 100})
        out.append(
            {
                "id": w["id"],
                "date": w["date"],
                "amount": w["amount_cents"] / 100,
                "from": w["label"],
                "purpose": purpose,
                "tax_payments": used,
            }
        )
    return sorted(out, key=lambda w: (w["date"], w["id"]))


def years(conn: sqlite3.Connection) -> list[int]:
    rows = conn.execute(
        """SELECT DISTINCT CAST(substr(t.date, 1, 4) AS INTEGER) AS y
           FROM transactions t JOIN categories c ON c.id = t.category_id
           WHERE c.kind = 'savings' ORDER BY y DESC"""
    ).fetchall()
    return [r["y"] for r in rows]


def year_overview(conn: sqlite3.Connection, year: int) -> dict:
    start, end = f"{year:04d}-01-01", f"{year + 1:04d}-01-01"
    moves = _movements(conn, start, end)
    wds = withdrawals(conn, start, end, moves)

    dests: dict[str, dict] = {}
    months: dict[str, dict] = defaultdict(lambda: {"by": defaultdict(lambda: {"put": 0, "took": 0, "n": 0})})
    for m in moves:
        d = dests.setdefault(
            m["key"],
            {"key": m["key"], "label": m["label"], "desc": m["desc"], "goals": set(), "put": 0, "took": 0, "n": 0,
             "renamable": m["key"].startswith("acct:")},
        )
        if m["goal"]:
            d["goals"].add(m["goal"])
        cents = m["amount_cents"]
        cell = months[m["date"][:7]]["by"][m["key"]]
        side = "put" if cents < 0 else "took"
        d[side] += abs(cents)
        cell[side] += abs(cents)
        d["n"] += 1
        cell["n"] += 1

    def money(c: int) -> float:
        return round(c / 100, 2)

    dest_list = sorted(dests.values(), key=lambda d: -(d["put"] + d["took"]))
    for d in dest_list:
        d["goals"] = sorted(d["goals"])
        d["net"] = money(d["put"] - d["took"])
        d["put"], d["took"] = money(d["put"]), money(d["took"])

    month_list = []
    for i in range(1, 13):
        key = f"{year:04d}-{i:02d}"
        by = months.get(key, {"by": {}})["by"]
        put = sum(v["put"] for v in by.values())
        took = sum(v["took"] for v in by.values())
        month_list.append(
            {
                "month": key,
                "by": {k: {"put": money(v["put"]), "took": money(v["took"]), "n": v["n"]} for k, v in by.items()},
                "put": money(put),
                "took": money(took),
                "net": money(put - took),
                "took_taxes": round(sum(w["amount"] for w in wds if w["purpose"] == "taxes" and w["date"].startswith(key)), 2),
            }
        )

    put = sum(d["put"] for d in dest_list)
    took = sum(d["took"] for d in dest_list)
    took_taxes = sum(w["amount"] for w in wds if w["purpose"] == "taxes")
    data_until = conn.execute("SELECT MAX(date) FROM transactions").fetchone()[0]
    return {
        "year": year,
        "data_until": data_until if data_until and start <= data_until < end else None,
        "totals": {
            "put": round(put, 2),
            "took": round(took, 2),
            "net": round(put - took, 2),
            "took_taxes": round(took_taxes, 2),
            "took_other": round(took - took_taxes, 2),
            # what savings would look like if the tax money is seen as a planned reserve, not a loss
            "net_excl_taxes": round(put - took + took_taxes, 2),
        },
        "destinations": dest_list,
        "months": month_list,
        "withdrawals": wds,
    }


def rename_account(conn: sqlite3.Connection, key: str, label: str) -> None:
    if not key.startswith("acct:"):
        raise ValueError("only own accounts can be renamed")
    iban = key.removeprefix("acct:")
    label = label.strip()
    if label:
        conn.execute(
            "INSERT INTO own_accounts(iban, label) VALUES (?, ?) ON CONFLICT(iban) DO UPDATE SET label = excluded.label",
            (iban, label),
        )
    else:
        conn.execute("DELETE FROM own_accounts WHERE iban = ?", (iban,))
