"""Compare one month with the other months, fairly.

A month that is still running is compared on the same days: November 1-23 against the 1st-23rd of
every other month. "Typical" is the median of the 12 complete months before, so a one-off month (the
yearly tax bill, a car repair) doesn't drag it around the way an average would.

Spending is counted like on the overview (see analytics): expense categories, refunds lower them,
savings and transfers are left out.
"""

import sqlite3
from calendar import monthrange
from statistics import median

from .analytics import _KIND, UNCATEGORIZED, _month_bounds, months as all_months, shift_month

TYPICAL_MONTHS = 12
BIG_PAYMENT = 300.0  # in the main currency; single payments at least this big are listed as explanations


def _first_full_month(conn: sqlite3.Connection) -> str | None:
    """The first month in which every account already has data from the 1st (earlier months are partial)."""
    firsts = [r[0] for r in conn.execute("SELECT MIN(date) FROM transactions GROUP BY account_id")]
    if not firsts:
        return None
    latest = max(firsts)
    return latest[:7] if latest[8:] == "01" else shift_month(latest[:7], 1)


def _rank(value: float, others: list[float]) -> dict:
    """1 = highest. Ties share the better place."""
    return {"pos": 1 + sum(1 for o in others if o > value + 0.005), "of": len(others) + 1}


def _med(values: list[float]) -> float | None:
    return round(median(values), 2) if values else None


def compare(conn: sqlite3.Connection, month: str | None = None) -> dict:
    available = all_months(conn)
    if not available:
        return {"month": None}
    month = month or available[0]
    start, end = _month_bounds(month)
    data_until = conn.execute("SELECT MAX(date) FROM transactions").fetchone()[0]
    running = data_until[:7]  # the month with the newest data isn't complete yet
    in_progress = month == running
    days_in_month = monthrange(int(month[:4]), int(month[5:]))[1]
    # a running month is compared on the same days; complete months as a whole (31 = every day)
    cutoff = int(data_until[8:10]) if in_progress else 31

    first = _first_full_month(conn) or month
    first = min(first, month)  # a month before the first complete one can still be looked at
    newest = available[0]

    rows = conn.execute(
        f"""SELECT substr(t.date, 1, 7) AS m, COALESCE(c.name, '{UNCATEGORIZED}') AS name, c.id AS id,
                   -SUM(t.amount_cents) AS full,
                   -SUM(CASE WHEN CAST(substr(t.date, 9, 2) AS INTEGER) <= ? THEN t.amount_cents ELSE 0 END) AS part
            FROM transactions t LEFT JOIN categories c ON c.id = t.category_id
            WHERE {_KIND} = 'expense' AND t.date >= ? AND t.date < ?
            GROUP BY m, name""",
        (cutoff, _month_bounds(first)[0], _month_bounds(newest)[1]),
    ).fetchall()
    income = {
        r["m"]: r["inc"] / 100
        for r in conn.execute(
            f"""SELECT substr(t.date, 1, 7) AS m, SUM(t.amount_cents) AS inc
                FROM transactions t LEFT JOIN categories c ON c.id = t.category_id
                WHERE {_KIND} = 'income' AND t.date >= ? AND t.date < ? GROUP BY m""",
            (_month_bounds(first)[0], _month_bounds(newest)[1]),
        )
    }

    # every month from the first complete one up to the newest, even if it has no spending
    month_list, m = [], first
    while m <= newest:
        month_list.append(m)
        m = shift_month(m, 1)
    cat_ids: dict[str, int | None] = {}
    by: dict[str, dict[str, tuple[float, float]]] = {m: {} for m in month_list}
    for r in rows:
        by[r["m"]][r["name"]] = (r["full"] / 100, r["part"] / 100)
        cat_ids.setdefault(r["name"], r["id"])

    # the months to compare with: every complete one except the month being looked at
    complete = [m for m in month_list if m != month and m != running]
    before = [m for m in complete if m < month][-TYPICAL_MONTHS:]
    last_year = shift_month(month, -12)
    prev = shift_month(month, -1)

    def full(m: str, cat: str | None = None) -> float:
        return by[m].get(cat, (0, 0))[0] if cat else sum(v[0] for v in by[m].values())

    def part(m: str, cat: str | None = None) -> float:
        return by[m].get(cat, (0, 0))[1] if cat else sum(v[1] for v in by[m].values())

    def stats(cat: str | None) -> dict:
        cur = part(month, cat)
        others = [part(m, cat) for m in complete]
        out = {
            "part": round(cur, 2),
            "full": None if in_progress else round(full(month, cat), 2),
            "typical_part": _med([part(m, cat) for m in before]),
            "typical_full": _med([full(m, cat) for m in before]),
            "min_part": round(min(others), 2) if others else None,
            "max_part": round(max(others), 2) if others else None,
            "rank": _rank(cur, others),
            "previous": {"month": prev, "part": round(part(prev, cat), 2), "full": round(full(prev, cat), 2)}
            if prev in by
            else None,
            "last_year": {"month": last_year, "part": round(part(last_year, cat), 2), "full": round(full(last_year, cat), 2)}
            if last_year in by and last_year in complete
            else None,
        }
        if in_progress:
            # what usually still comes after this day (rent, end-of-month bills) ...
            rest = _med([full(m, cat) - part(m, cat) for m in before]) or 0.0
            # ... minus big bills that already came early this month (an insurance premium on the 2nd
            # instead of the 31st), so they aren't expected a second time. Only where the rest of
            # the month is usually such a bill: a big grocery shop doesn't replace the later ones.
            early = early_big.get(cat, 0.0) if cat is not None and rest >= BIG_PAYMENT else 0.0
            out["estimate"] = round(cur + max(0.0, rest - early), 2)
        return out

    early_big = {
        r["name"]: r["cents"] / 100
        for r in conn.execute(
            f"""SELECT COALESCE(c.name, '{UNCATEGORIZED}') AS name, -SUM(t.amount_cents) AS cents
                FROM transactions t LEFT JOIN categories c ON c.id = t.category_id
                WHERE {_KIND} = 'expense' AND t.date >= ? AND t.date < ? AND -t.amount_cents >= ?
                GROUP BY name""",
            (start, end, int(BIG_PAYMENT * 100)),
        )
    }

    names = {n for m in month_list for n in by[m]}
    categories = []
    for name in names:
        s = stats(name)
        if not s["part"] and not s["typical_full"]:
            continue
        s["history"] = [{"month": m, "part": round(part(m, name), 2), "full": round(full(m, name), 2)} for m in month_list]
        categories.append({"category": name, "category_id": cat_ids.get(name), **s})
    categories.sort(key=lambda c: (-c["part"], -(c["typical_full"] or 0)))

    total = stats(None)
    if in_progress:
        total["estimate"] = round(sum(c.get("estimate", 0) for c in categories), 2)

    big = conn.execute(
        f"""SELECT t.id, t.date, t.merchant, COALESCE(c.name, '{UNCATEGORIZED}') AS category, -t.amount_cents AS cents
            FROM transactions t LEFT JOIN categories c ON c.id = t.category_id
            WHERE {_KIND} = 'expense' AND t.date >= ? AND t.date < ? AND -t.amount_cents >= ?
            ORDER BY cents DESC""",
        (start, end, int(BIG_PAYMENT * 100)),
    ).fetchall()

    return {
        "month": month,
        "in_progress": in_progress,
        "data_until": data_until,
        "cutoff_day": cutoff if in_progress else days_in_month,
        "days_in_month": days_in_month,
        "typical_months": before,
        "total": total,
        "income": {
            "part": round(income.get(month, 0.0), 2),
            "typical_full": _med([income.get(m, 0.0) for m in before]),
        },
        "months": [
            {"month": m, "part": round(part(m), 2), "full": round(full(m), 2), "complete": m != running}
            for m in month_list
        ],
        "categories": categories,
        "big_payments": [
            {"id": r["id"], "date": r["date"], "merchant": r["merchant"], "category": r["category"], "amount": r["cents"] / 100}
            for r in big
        ],
    }
