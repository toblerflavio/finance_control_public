"""When you spend: weekdays, the pay cycle, small purchases and the most expensive days.

Only everyday spending counts: expense categories without fixed costs (rent, insurance,
taxes, phone, subscriptions, donations). The period ends at the last day both the bank
and the card have data, so a card export that lags behind doesn't make recent weeks look
cheaper than they were. Dates are the booking value date, which for debit card and TWINT
payments is usually the day you paid (sometimes the next working day).
"""

import sqlite3
from collections import Counter, defaultdict
from datetime import date, timedelta

FIXED_CATEGORIES = (
    "Housing & Utilities",
    "Health & Insurance",
    "Taxes & Government",
    "Telecom & Internet",
    "Subscriptions & Digital",
    "Donations",
)
SALARY_CATEGORY = "Salary"
PAYDAY_MIN_CENTS = 100_000  # a salary payment, not a small refund from the employer
SMALL_LIMIT = 20.0
# single payments this big (car repair, a holiday paid via TWINT) say little about habits:
# they're left out of the weekday / pay cycle / category patterns and listed on their own
ONE_OFF_LIMIT = 300.0
CYCLE_BUCKETS = [(1, 7, "Week 1"), (8, 14, "Week 2"), (15, 21, "Week 3"), (22, 99, "Day 22+")]
HEATMAP_CATEGORIES = 8
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def complete_until(conn: sqlite3.Connection) -> str | None:
    """Last day for which every account has data."""
    rows = conn.execute("SELECT MAX(date) AS d FROM transactions GROUP BY account_id").fetchall()
    days = [r["d"] for r in rows if r["d"]]
    return min(days) if days else None


def years(conn: sqlite3.Connection) -> list[int]:
    rows = conn.execute("SELECT DISTINCT CAST(substr(date, 1, 4) AS INTEGER) AS y FROM transactions ORDER BY y DESC")
    return [r["y"] for r in rows]


def _period(conn: sqlite3.Connection, year: int | None) -> tuple[date, date, str] | None:
    until = complete_until(conn)
    first = conn.execute("SELECT MIN(date) FROM transactions").fetchone()[0]
    if not until or not first:
        return None
    end = date.fromisoformat(until)
    data_start = date.fromisoformat(first)
    if year is None:  # last 12 months of complete data
        start = max(data_start, end - timedelta(days=364))
        return start, end, "last12"
    start = max(data_start, date(year, 1, 1))
    end = min(end, date(year, 12, 31))
    return (start, end, str(year)) if start <= end else None


def _days(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def overview(conn: sqlite3.Connection, year: int | None = None) -> dict:
    period = _period(conn, year)
    base = {"years": years(conn), "complete_until": complete_until(conn)}
    if period is None:
        return {**base, "period": None}
    start, end, key = period
    marks = ",".join("?" * len(FIXED_CATEGORIES))
    rows = conn.execute(
        f"""SELECT t.id, t.date, -t.amount_cents / 100.0 AS amount, t.merchant, c.name AS category
            FROM transactions t JOIN categories c ON c.id = t.category_id
            WHERE c.kind = 'expense' AND t.amount_cents < 0 AND c.name NOT IN ({marks})
              AND t.date BETWEEN ? AND ? ORDER BY t.date""",
        (*FIXED_CATEGORIES, start.isoformat(), end.isoformat()),
    ).fetchall()
    all_rows = rows
    one_offs = [r for r in all_rows if r["amount"] >= ONE_OFF_LIMIT]
    rows = [r for r in all_rows if r["amount"] < ONE_OFF_LIMIT]
    n_days = (end - start).days + 1
    total = sum(r["amount"] for r in all_rows)
    everyday = sum(r["amount"] for r in rows)

    # ---- weekdays: average per calendar day of that weekday
    day_count = Counter(d.weekday() for d in _days(start, end))
    wd_total: dict[int, float] = defaultdict(float)
    wd_n: Counter = Counter()
    for r in rows:
        w = date.fromisoformat(r["date"]).weekday()
        wd_total[w] += r["amount"]
        wd_n[w] += 1
    weekdays = [
        {
            "weekday": w,
            "label": WEEKDAYS[w],
            "total": round(wd_total[w], 2),
            "days": day_count[w],
            "per_day": round(wd_total[w] / day_count[w], 2) if day_count[w] else 0,
            "n": wd_n[w],
        }
        for w in range(7)
    ]
    wkend_days = day_count[5] + day_count[6]
    week_days = n_days - wkend_days
    weekend = {
        "weekend_per_day": round((wd_total[5] + wd_total[6]) / wkend_days, 2) if wkend_days else None,
        "weekday_per_day": round(sum(wd_total[w] for w in range(5)) / week_days, 2) if week_days else None,
    }

    # ---- pay cycle: days since the last salary payment
    paydays = [
        date.fromisoformat(r["date"])
        for r in conn.execute(
            """SELECT DISTINCT t.date FROM transactions t JOIN categories c ON c.id = t.category_id
               WHERE c.name = ? AND t.amount_cents >= ? ORDER BY t.date""",
            (SALARY_CATEGORY, PAYDAY_MIN_CENTS),
        )
    ]
    cycle = None
    if paydays and paydays[0] <= end:
        by_day = defaultdict(float)
        for r in rows:
            by_day[r["date"]] += r["amount"]
        buckets = {label: {"label": label, "total": 0.0, "days": 0} for _, _, label in CYCLE_BUCKETS}
        idx = 0
        for d in _days(start, end):
            while idx + 1 < len(paydays) and paydays[idx + 1] <= d:
                idx += 1
            if paydays[idx] > d:
                continue  # before the first salary we know about
            since = (d - paydays[idx]).days + 1
            label = next(lbl for lo, hi, lbl in CYCLE_BUCKETS if lo <= since <= hi)
            buckets[label]["total"] += by_day.get(d.isoformat(), 0.0)
            buckets[label]["days"] += 1
        cycle = {
            "buckets": [
                {**b, "total": round(b["total"], 2), "per_day": round(b["total"] / b["days"], 2) if b["days"] else 0}
                for b in buckets.values()
            ],
            "paydays": [p.isoformat() for p in paydays if start <= p <= end],
            "typical_day": Counter(p.day for p in paydays).most_common(1)[0][0],
        }

    # ---- categories x weekdays: average per week
    weeks = n_days / 7
    cat_total: dict[str, float] = defaultdict(float)
    cat_wd: dict[str, list[float]] = defaultdict(lambda: [0.0] * 7)
    for r in rows:
        cat_total[r["category"]] += r["amount"]
        cat_wd[r["category"]][date.fromisoformat(r["date"]).weekday()] += r["amount"]
    top_cats = [c for c, _ in sorted(cat_total.items(), key=lambda kv: -kv[1])[:HEATMAP_CATEGORIES]]
    heatmap = [
        {"category": c, "per_week": [round(v / weeks, 2) for v in cat_wd[c]], "total": round(cat_total[c], 2)}
        for c in top_cats
    ]

    # ---- small purchases
    small = [r for r in rows if r["amount"] < SMALL_LIMIT]
    by_merchant: dict[str, list] = defaultdict(lambda: [0, 0.0])
    for r in small:
        by_merchant[r["merchant"]][0] += 1
        by_merchant[r["merchant"]][1] += r["amount"]
    months = n_days / 30.44
    small_info = {
        "limit": SMALL_LIMIT,
        "n": len(small),
        "total": round(sum(r["amount"] for r in small), 2),
        "per_month": round(sum(r["amount"] for r in small) / months, 2) if months else 0,
        "n_per_week": round(len(small) / weeks, 1) if weeks else 0,
        "share_of_purchases": round(len(small) / len(rows) * 100) if rows else 0,
        "merchants": [
            {"merchant": m, "n": v[0], "total": round(v[1], 2)}
            for m, v in sorted(by_merchant.items(), key=lambda kv: -kv[1][1])[:10]
        ],
    }

    # ---- most expensive days
    days: dict[str, list] = defaultdict(list)
    for r in all_rows:
        days[r["date"]].append(r)
    top_days = []
    for d, items in sorted(days.items(), key=lambda kv: -sum(r["amount"] for r in kv[1]))[:10]:
        items = sorted(items, key=lambda r: -r["amount"])
        top_days.append(
            {
                "date": d,
                "weekday": WEEKDAYS[date.fromisoformat(d).weekday()],
                "total": round(sum(r["amount"] for r in items), 2),
                "items": [{"id": r["id"], "merchant": r["merchant"], "category": r["category"], "amount": r["amount"]} for r in items[:5]],
                "more": max(0, len(items) - 5),
            }
        )
    no_spend = sum(1 for d in _days(start, end) if d.isoformat() not in days)

    return {
        **base,
        "period": {"key": key, "start": start.isoformat(), "end": end.isoformat(), "days": n_days},
        "totals": {
            "total": round(total, 2),
            "per_day": round(total / n_days, 2),
            "everyday": round(everyday, 2),
            "everyday_per_day": round(everyday / n_days, 2),
            "n": len(all_rows),
            "no_spend_days": no_spend,
        },
        "weekdays": weekdays,
        "weekend": weekend,
        "cycle": cycle,
        "heatmap": heatmap,
        "small": small_info,
        "top_days": top_days,
        "one_offs": {
            "limit": ONE_OFF_LIMIT,
            "total": round(sum(r["amount"] for r in one_offs), 2),
            "items": [
                {"id": r["id"], "date": r["date"], "merchant": r["merchant"], "category": r["category"], "amount": r["amount"]}
                for r in sorted(one_offs, key=lambda r: -r["amount"])
            ],
        },
        "excluded": list(FIXED_CATEGORIES),
    }
