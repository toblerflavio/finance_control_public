"""Monthly summaries for the dashboard. Amounts returned in CHF (float).

How totals are counted, by category kind:
  expense  -> spending (refunds in an expense category reduce spending)
  income   -> income
  savings  -> put aside, shown separately
  transfer -> ignored (credit card bill, moves between own accounts)
Uncategorized transactions count as spending or income by their sign.
"""

import sqlite3
from datetime import date

from .savings import withdrawals as savings_withdrawals

UNCATEGORIZED = "Uncategorized"

_KIND = "COALESCE(c.kind, CASE WHEN t.amount_cents < 0 THEN 'expense' ELSE 'income' END)"


def _month_bounds(month: str) -> tuple[str, str]:
    y, m = map(int, month.split("-"))
    start = date(y, m, 1)
    end = date(y + (m == 12), m % 12 + 1, 1)
    return start.isoformat(), end.isoformat()


def period_bounds(period: str) -> tuple[str, str]:
    """'2026' -> the whole year, '2026-10' -> that month."""
    if len(period) == 4:
        y = int(period)
        return f"{y:04d}-01-01", f"{y + 1:04d}-01-01"
    return _month_bounds(period)


def shift_period(period: str, delta: int) -> str:
    return f"{int(period) + delta:04d}" if len(period) == 4 else shift_month(period, delta)


def shift_month(month: str, delta: int) -> str:
    y, m = map(int, month.split("-"))
    idx = y * 12 + (m - 1) + delta
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def months(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT DISTINCT substr(date, 1, 7) AS m FROM transactions ORDER BY m DESC").fetchall()
    return [r["m"] for r in rows]


def _totals(conn: sqlite3.Connection, start: str, end: str) -> dict:
    row = conn.execute(
        f"""SELECT
              COALESCE(SUM(CASE WHEN {_KIND} = 'income'  THEN t.amount_cents END), 0) AS income,
              COALESCE(-SUM(CASE WHEN {_KIND} = 'expense' THEN t.amount_cents END), 0) AS expenses,
              COALESCE(-SUM(CASE WHEN {_KIND} = 'savings' AND t.amount_cents < 0 THEN t.amount_cents END), 0) AS saved,
              COALESCE(SUM(CASE WHEN {_KIND} = 'savings' AND t.amount_cents > 0 THEN t.amount_cents END), 0) AS withdrawn
            FROM transactions t LEFT JOIN categories c ON c.id = t.category_id
            WHERE t.date >= ? AND t.date < ?""",
        (start, end),
    ).fetchone()
    income, expenses = row["income"] / 100, row["expenses"] / 100
    saved, withdrawn = row["saved"] / 100, row["withdrawn"] / 100
    net = income - expenses
    return {
        "income": round(income, 2),
        "expenses": round(expenses, 2),
        # savings = net amount put aside; saved / withdrawn = money moved into / taken back out of savings
        "savings": round(saved - withdrawn, 2),
        "saved": round(saved, 2),
        "withdrawn": round(withdrawn, 2),
        "net": round(net, 2),
        "savings_rate": round(net / income * 100, 1) if income > 0 else None,
    }


def _by_category(conn: sqlite3.Connection, start: str, end: str) -> dict[str, dict]:
    rows = conn.execute(
        f"""SELECT COALESCE(c.name, '{UNCATEGORIZED}') AS name, c.id AS id,
                   -SUM(t.amount_cents) AS spent, COUNT(*) AS n
            FROM transactions t LEFT JOIN categories c ON c.id = t.category_id
            WHERE t.date >= ? AND t.date < ? AND {_KIND} = 'expense'
            GROUP BY name""",
        (start, end),
    ).fetchall()
    return {r["name"]: {"id": r["id"], "amount": r["spent"] / 100, "count": r["n"]} for r in rows}


def _months_with_data(conn: sqlite3.Connection, start: str, end: str) -> int:
    return conn.execute(
        "SELECT COUNT(DISTINCT substr(date,1,7)) FROM transactions WHERE date >= ? AND date < ?", (start, end)
    ).fetchone()[0]


def summary(conn: sqlite3.Connection, month: str) -> dict:
    """Summary for a month ('2026-10') or a whole year ('2026'), compared with the period before."""
    is_year = len(month) == 4
    start, end = period_bounds(month)
    p_start, p_end = period_bounds(shift_period(month, -1))

    current = _by_category(conn, start, end)
    previous = _by_category(conn, p_start, p_end)
    if is_year:
        avg3, covered = {}, 0
    else:
        avg_start, _ = _month_bounds(shift_month(month, -3))
        avg3 = _by_category(conn, avg_start, start)  # the 3 months before this one
        # only average over months that actually have data
        covered = _months_with_data(conn, avg_start, start)

    categories = []
    for name in sorted(set(current) | set(previous), key=lambda n: -current.get(n, {}).get("amount", 0)):
        cur = current.get(name, {})
        categories.append(
            {
                "category": name,
                "category_id": cur.get("id") or previous.get(name, {}).get("id"),
                "amount": round(cur.get("amount", 0), 2),
                "count": cur.get("count", 0),
                "previous": round(previous.get(name, {}).get("amount", 0), 2),
                "avg_3m": round(avg3[name]["amount"] / covered, 2) if covered and name in avg3 else None,
            }
        )

    merchants = conn.execute(
        f"""SELECT t.merchant, COALESCE(c.name, '{UNCATEGORIZED}') AS category,
                   -SUM(t.amount_cents) AS spent, COUNT(*) AS n
            FROM transactions t LEFT JOIN categories c ON c.id = t.category_id
            WHERE t.date >= ? AND t.date < ? AND {_KIND} = 'expense'
            GROUP BY t.merchant ORDER BY spent DESC LIMIT 10""",
        (start, end),
    ).fetchall()

    uncategorized = conn.execute(
        "SELECT COUNT(*) FROM transactions WHERE category_id IS NULL AND date >= ? AND date < ?", (start, end)
    ).fetchone()[0]

    data_until = conn.execute("SELECT MAX(date) FROM transactions").fetchone()[0]
    savings_cat = conn.execute("SELECT id FROM categories WHERE kind = 'savings' ORDER BY id LIMIT 1").fetchone()
    return {
        "month": month,
        "kind": "year" if is_year else "month",
        "months_with_data": _months_with_data(conn, start, end),
        "previous_months_with_data": _months_with_data(conn, p_start, p_end),
        # the month isn't complete yet if the newest imported data is inside it
        "in_progress_until": data_until if data_until and start <= data_until < end else None,
        "totals": _totals(conn, start, end),
        "previous_totals": _totals(conn, p_start, p_end),
        "categories": categories,
        "top_merchants": [
            {"merchant": r["merchant"], "category": r["category"], "amount": r["spent"] / 100, "count": r["n"]}
            for r in merchants
        ],
        "uncategorized_count": uncategorized,
        "savings_category_id": savings_cat["id"] if savings_cat else None,
        # part of this month's withdrawals from savings that paid tax bills (planned, not overspending)
        "withdrawn_for_taxes": round(
            sum(w["amount"] for w in savings_withdrawals(conn, start, end) if w["purpose"] == "taxes"), 2
        ),
    }


def trend(conn: sqlite3.Connection, n_months: int = 12, category_id: int | None = None, until: str | None = None) -> list[dict]:
    """n_months ending with `until` (yyyy-mm, default: newest month with data)."""
    all_months = months(conn)
    if not all_months:
        return []
    last = min(until, all_months[0]) if until else all_months[0]
    out = []
    for i in range(n_months - 1, -1, -1):
        m = shift_month(last, -i)
        start, end = _month_bounds(m)
        if category_id is not None:
            spent = conn.execute(
                "SELECT COALESCE(-SUM(amount_cents), 0) FROM transactions WHERE category_id = ? AND date >= ? AND date < ?",
                (category_id, start, end),
            ).fetchone()[0]
            out.append({"month": m, "expenses": round(spent / 100, 2)})
        else:
            out.append({"month": m, **_totals(conn, start, end)})
    # drop leading empty months so a fresh install doesn't show 11 blank bars
    while out and not any(out[0].get(k) for k in ("income", "expenses", "savings")):
        out.pop(0)
    return out
