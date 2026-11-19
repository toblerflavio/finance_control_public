"""Eating out: restaurant and takeaway payments, alone vs. with friends.

A "meal" is an outgoing payment in the eating-out category. You tag each one as 'alone' or 'friends'.
TWINT payments friends send back for a meal can be linked to it: the repayment then moves into the
eating-out category (so it lowers that spending everywhere instead of counting as income) and the
meal shows its net cost.
"""

import sqlite3
from collections import defaultdict
from datetime import date
from statistics import median

from .categorize import recategorize_all
from .db import get_setting

EATING_CATEGORY = "Restaurants & Takeaway"
REPAY_WINDOW_DAYS = 3  # friends usually pay back the same or the next few days
SETTING_ALONE_LIMIT = "eating.alone_limit"

def _category_id(conn: sqlite3.Connection) -> int | None:
    row = conn.execute("SELECT id FROM categories WHERE name = ?", (EATING_CATEGORY,)).fetchone()
    return row["id"] if row else None


def _meals(conn: sqlite3.Connection, cat_id: int) -> list[dict]:
    rows = conn.execute(
        """SELECT id, date, merchant, -amount_cents AS cents, company
           FROM transactions WHERE category_id = ? AND amount_cents < 0 ORDER BY date, id""",
        (cat_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def _repayments(conn: sqlite3.Connection) -> dict[int, list[dict]]:
    rows = conn.execute(
        """SELECT r.meal_id, t.id, t.date, t.merchant, t.amount_cents AS cents
           FROM meal_repayments r JOIN transactions t ON t.id = r.repayment_id ORDER BY t.date"""
    ).fetchall()
    out: dict[int, list[dict]] = defaultdict(list)
    for r in rows:
        out[r["meal_id"]].append({"id": r["id"], "date": r["date"], "merchant": r["merchant"], "amount": r["cents"] / 100})
    return out


def _candidates(conn: sqlite3.Connection, start: str, end: str) -> list[dict]:
    """Incoming TWINT from people that aren't linked yet and weren't categorized by hand as something else."""
    rows = conn.execute(
        """SELECT t.id, t.date, t.merchant, t.amount_cents AS cents
           FROM transactions t LEFT JOIN categories c ON c.id = t.category_id
           WHERE t.tx_type = 'p2p_in' AND t.amount_cents > 0
             AND t.date >= ? AND t.date < date(?, '+4 days')
             AND t.id NOT IN (SELECT repayment_id FROM meal_repayments)
             AND (t.category_id IS NULL OR c.kind = 'income')""",
        (start, end),
    ).fetchall()
    return [dict(r) for r in rows]


def _assign_candidates(meals: list[dict], cands: list[dict], repaid: dict[int, list[dict]]) -> dict[int, list[dict]]:
    """Each incoming TWINT is suggested for at most one meal: the closest one before it (0-3 days),
    the bigger bill on a tie, and only while the repayments stay below the bill."""
    out: dict[int, list[dict]] = defaultdict(list)
    room = {m["id"]: m["cents"] - round(sum(r["amount"] for r in repaid.get(m["id"], [])) * 100) for m in meals}
    for c in sorted(cands, key=lambda c: (c["date"], -c["cents"])):
        cd = date.fromisoformat(c["date"])
        options = []
        for m in meals:
            gap = (cd - date.fromisoformat(m["date"])).days
            if 0 <= gap <= REPAY_WINDOW_DAYS and c["cents"] < room[m["id"]]:
                options.append((gap, -m["cents"], m["id"]))
        if options:
            _, _, meal_id = min(options)
            out[meal_id].append(c)
            room[meal_id] -= c["cents"]
    return out


def overview(conn: sqlite3.Connection, year: int | None = None) -> dict:
    cat_id = _category_id(conn)
    data_until = conn.execute("SELECT MAX(date) FROM transactions").fetchone()[0]
    limit = get_setting(conn, SETTING_ALONE_LIMIT)
    base = {
        "category": EATING_CATEGORY,
        "category_id": cat_id,
        "data_until": data_until,
        "alone_limit": float(limit) if limit else None,
    }
    if cat_id is None or not data_until:
        return {**base, "years": [], "year": None, "meals": [], "months": [], "totals": None}

    meals = _meals(conn, cat_id)
    years = sorted({int(m["date"][:4]) for m in meals}, reverse=True)
    y = year if year in years else (years[0] if years else int(data_until[:4]))
    start, end = f"{y:04d}-01-01", f"{y + 1:04d}-01-01"

    repaid = _repayments(conn)
    typical = defaultdict(list)  # merchant -> amounts, to guess group orders
    for m in meals:
        typical[m["merchant"]].append(m["cents"])
    typical_amount = {k: median(v) for k, v in typical.items()}

    year_meals = [m for m in meals if start <= m["date"] < end]
    assigned = _assign_candidates(year_meals, _candidates(conn, start, end), repaid)
    out_meals = []
    for m in year_meals:
        links = repaid.get(m["id"], [])
        repaid_cents = round(sum(r["amount"] for r in links) * 100)
        cand = [
            {"id": c["id"], "date": c["date"], "merchant": c["merchant"], "amount": c["cents"] / 100}
            for c in assigned.get(m["id"], [])
        ]
        # guess: someone paid back / will pay back, or clearly more than this place usually costs -> friends
        group_sized = m["cents"] >= 2 * typical_amount.get(m["merchant"], m["cents"]) and m["cents"] >= 4000
        suggested = "friends" if links or cand or group_sized else "alone"
        out_meals.append(
            {
                "id": m["id"],
                "date": m["date"],
                "merchant": m["merchant"],
                "amount": m["cents"] / 100,
                "repaid": repaid_cents / 100,
                "net": (m["cents"] - repaid_cents) / 100,
                "company": m["company"],
                "suggested": suggested,
                "repayments": links,
                "candidates": cand,
            }
        )

    # per month
    months = []
    for i in range(1, 13):
        key = f"{y:04d}-{i:02d}"
        if key > data_until[:7]:
            break
        ms = [m for m in out_meals if m["date"].startswith(key)]
        row = {"month": key}
        for tag in ("alone", "friends", None):
            sel = [m for m in ms if m["company"] == tag]
            row[tag or "untagged"] = {"n": len(sel), "net": round(sum(m["net"] for m in sel), 2)}
        row["repaid"] = round(sum(m["repaid"] for m in ms), 2)
        row["total"] = {"n": len(ms), "net": round(sum(m["net"] for m in ms), 2)}
        months.append(row)

    def totals(sel: list[dict]) -> dict:
        return {"n": len(sel), "net": round(sum(m["net"] for m in sel), 2), "gross": round(sum(m["amount"] for m in sel), 2)}

    totals_ = {
        "all": totals(out_meals),
        "alone": totals([m for m in out_meals if m["company"] == "alone"]),
        "friends": totals([m for m in out_meals if m["company"] == "friends"]),
        "untagged": totals([m for m in out_meals if m["company"] is None]),
        "repaid": round(sum(m["repaid"] for m in out_meals), 2),
    }

    return {
        **base,
        "years": years,
        "year": y,
        "meals": out_meals,
        "months": months,
        "totals": totals_,
    }


def set_company(conn: sqlite3.Connection, ids: list[int], company: str | None) -> int:
    marks = ",".join("?" * len(ids))
    cur = conn.execute(f"UPDATE transactions SET company = ? WHERE id IN ({marks})", [company, *ids])
    return cur.rowcount


def link_repayment(conn: sqlite3.Connection, meal_id: int, repayment_id: int) -> None:
    cat_id = _category_id(conn)
    meal = conn.execute("SELECT * FROM transactions WHERE id = ?", (meal_id,)).fetchone()
    rep = conn.execute("SELECT * FROM transactions WHERE id = ?", (repayment_id,)).fetchone()
    if not meal or not rep or meal["amount_cents"] >= 0 or rep["amount_cents"] <= 0:
        raise ValueError("not a meal / repayment pair")
    conn.execute(
        "INSERT INTO meal_repayments(repayment_id, meal_id) VALUES (?, ?) "
        "ON CONFLICT(repayment_id) DO UPDATE SET meal_id = excluded.meal_id",
        (repayment_id, meal_id),
    )
    # the money back reduces eating-out spending instead of counting as income
    conn.execute(
        "UPDATE transactions SET category_id = ?, category_source = 'manual' WHERE id = ?", (cat_id, repayment_id)
    )
    if meal["company"] is None:
        conn.execute("UPDATE transactions SET company = 'friends' WHERE id = ?", (meal_id,))


def unlink_repayment(conn: sqlite3.Connection, repayment_id: int) -> None:
    conn.execute("DELETE FROM meal_repayments WHERE repayment_id = ?", (repayment_id,))
    # hand it back to the rules (normally "TWINT from People")
    conn.execute("UPDATE transactions SET category_source = 'rule' WHERE id = ?", (repayment_id,))
    recategorize_all(conn)
