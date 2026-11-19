"""Detects recurring payments (subscriptions, insurance, phone bills, ...).

Per merchant, outgoing payments are clustered by similar amount (so e.g. three
different Patreon memberships are three subscriptions). Payments of one cluster that
fall within a few days of each other form one "event" (two identical subscriptions
charged on the same day). If the gaps between events match a known rhythm
(weekly, monthly, quarterly, half-yearly, yearly) consistently, it's recurring.
"""

import sqlite3
from dataclasses import dataclass, field
from datetime import date
from statistics import median

# name, nominal days, tolerance in days, minimum number of events
FREQUENCIES = [
    ("weekly", 7, 1.5, 4),
    ("monthly", 30.44, 4, 3),
    ("bi-monthly", 60.88, 6, 3),  # e.g. health insurance billed every 2 months
    ("quarterly", 91.3, 10, 3),
    ("half-yearly", 182.6, 15, 2),
    ("yearly", 365.25, 20, 2),
]
AMOUNT_TOLERANCE = 0.15  # +-15% (covers FX-converted subscriptions)
SAME_EVENT_DAYS = 3
MIN_REGULAR_SHARE = 0.75

# Second pass over what's left, only where subscriptions and contracts live (shops and
# restaurants produce look-alike coincidences):
# contracts whose yearly price may jump (insurance premiums, fees); only bigger amounts
YEARLY_CHANGE_CATEGORIES = {"Health & Insurance", "Housing & Utilities", "Telecom & Internet", "Taxes & Government", "Donations"}
YEARLY_CHANGE_MIN_AMOUNT = 50.0
CONTRACT_CATEGORIES = {
    None,
    "Subscriptions & Digital",
    "Telecom & Internet",
    "Health & Insurance",
    "Housing & Utilities",
    "Donations",
    "Taxes & Government",
    "Other Expenses",
}
SHORT_AMOUNT_TOLERANCE = 0.02  # 2 monthly payments of the same amount: a short subscription
YEARLY_PRICE_RANGE = (0.65, 1.5)  # yearly contracts may change price a lot from one year to the next
YEARLY_DAY_TOLERANCE = 10


@dataclass
class Payment:
    id: int
    date: date
    amount: float  # positive CHF
    category: str | None


@dataclass
class Recurring:
    key: str
    merchant: str
    category: str | None
    frequency: str
    interval_days: float
    amount: float  # typical amount of one charge
    per_event: int  # charges per period (e.g. 2 identical subscriptions)
    monthly_cost: float
    yearly_cost: float
    first_date: str
    last_date: str
    next_expected: str
    occurrences: int
    active: bool
    price_change_pct: float | None
    price_change_date: str | None
    status: str = "new"  # new | known | ignored | cancelled
    tags: list[str] = field(default_factory=list)
    history: list[dict] = field(default_factory=list)
    # your decision about this item (see recurring_marks)
    mark_id: int | None = None
    marked_at: str | None = None  # for "cancelled": the cancellation date
    marked_amount: float | None = None  # amount when you made the decision
    # "charged_after_cancel" | "price_changed" | None
    alert: str | None = None
    charges_after_cancel: list[dict] = field(default_factory=list)


def _cluster_by_amount(payments: list[Payment]) -> list[list[Payment]]:
    clusters: list[list[Payment]] = []
    for p in sorted(payments, key=lambda p: p.amount):
        if clusters:
            c = clusters[-1]
            base = median(x.amount for x in c)
            if p.amount <= base * (1 + AMOUNT_TOLERANCE) + 0.3:
                c.append(p)
                continue
        clusters.append([p])
    return clusters


def _events(cluster: list[Payment]) -> list[list[Payment]]:
    events: list[list[Payment]] = []
    for p in sorted(cluster, key=lambda p: p.date):
        if events and (p.date - events[-1][0].date).days <= SAME_EVENT_DAYS:
            events[-1].append(p)
        else:
            events.append([p])
    return events


def _match_frequency(intervals: list[int], n_events: int):
    if not intervals:
        return None
    for name, nominal, tol, min_events in FREQUENCIES:
        if n_events < min_events:
            continue
        ok = 0
        for gap in intervals:
            # allow one missed period (gap of ~2x) without breaking the rhythm
            k = max(1, round(gap / nominal))
            if k <= 2 and abs(gap - k * nominal) <= tol * k:
                ok += 1
        if ok / len(intervals) >= MIN_REGULAR_SHARE and abs(median(intervals) - nominal) <= tol * 1.5:
            return name, nominal
    return None


def _rhythm(cluster: list[Payment]):
    events = _events(cluster)
    dates = [e[0].date for e in events]
    intervals = [(b - a).days for a, b in zip(dates, dates[1:])]
    return _match_frequency(intervals, len(events))


def _extend_with_price_changes(cluster: list[Payment], nominal: float, leftovers: list[Payment]) -> None:
    """A price change > AMOUNT_TOLERANCE lands in another amount cluster. If such a
    payment arrives exactly when the next charge is due, it belongs to this subscription."""
    tol = next(t for n, nom, t, _ in FREQUENCIES if nom == nominal)
    while True:
        last = max(cluster, key=lambda p: p.date)
        due = last.date.toordinal() + nominal
        candidates = [
            p for p in leftovers
            if abs(p.date.toordinal() - due) <= tol and 0.66 <= p.amount / last.amount <= 1.5
        ]
        if not candidates:
            return
        best = min(candidates, key=lambda p: abs(p.date.toordinal() - due))
        leftovers.remove(best)
        cluster.append(best)


def _merge_successive(candidates: list[tuple[list[Payment], tuple[str, float]]]):
    """Old price (stops) + new price (starts one period later) = one subscription."""
    candidates = sorted(candidates, key=lambda c: min(p.date for p in c[0]))
    merged: list[tuple[list[Payment], tuple[str, float]]] = []
    for cluster, freq in candidates:
        nominal = freq[1]
        tol = next(t for _, nom, t, _ in FREQUENCIES if nom == nominal)
        first = min(cluster, key=lambda p: p.date)
        target = None
        for prev, prev_freq in merged:
            last = max(prev, key=lambda p: p.date)
            if (
                prev_freq == freq
                and abs((first.date - last.date).days - nominal) <= tol
                and 0.66 <= first.amount / last.amount <= 1.5
            ):
                target = prev
                break
        if target is not None:
            target.extend(cluster)
        else:
            merged.append((cluster, freq))
    return merged


def _short_monthly(leftovers: list[Payment]) -> list[list[Payment]]:
    """Exactly two payments of the same amount about a month apart (a service tried for 2 months)."""
    out = []
    pool = sorted(leftovers, key=lambda p: p.date)
    used: set[int] = set()
    for i, a in enumerate(pool):
        if a.id in used:
            continue
        for b in pool[i + 1:]:
            if b.id in used:
                continue
            gap = (b.date - a.date).days
            if gap > 30.44 + 4:
                break
            if abs(gap - 30.44) <= 4 and abs(b.amount / a.amount - 1) <= SHORT_AMOUNT_TOLERANCE:
                out.append([a, b])
                used.update({a.id, b.id})
                break
    # a third payment of that amount would have made it a normal subscription; keep only true pairs
    return [pair for pair in out if sum(1 for p in leftovers if abs(p.amount / pair[0].amount - 1) <= SHORT_AMOUNT_TOLERANCE) == 2]


def _yearly_with_price_change(leftovers: list[Payment]) -> list[list[Payment]]:
    """Same time every year, but the price moved more than the normal tolerance (+25% insurance)."""
    pool = sorted(leftovers, key=lambda p: p.date)
    used: set[int] = set()
    chains = []
    for a in pool:
        if a.id in used:
            continue
        chain = [a]
        while True:
            last = chain[-1]
            cands = [
                p for p in pool
                if p.id not in used and p not in chain
                and abs((p.date - last.date).days - 365.25) <= YEARLY_DAY_TOLERANCE
                and YEARLY_PRICE_RANGE[0] <= p.amount / last.amount <= YEARLY_PRICE_RANGE[1]
            ]
            if not cands:
                break
            chain.append(min(cands, key=lambda p: abs(p.amount / last.amount - 1)))
        if len(chain) >= 2:
            used.update(p.id for p in chain)
            chains.append(chain)
    return chains


def detect(payments_by_merchant: dict[str, list[Payment]], reference: date) -> list[Recurring]:
    found: list[Recurring] = []
    for merchant, payments in payments_by_merchant.items():
        candidates = []
        leftovers: list[Payment] = []
        for cluster in _cluster_by_amount(payments):
            freq = _rhythm(cluster)
            if freq:
                candidates.append((cluster, freq))
            else:
                leftovers.extend(cluster)
        candidates = _merge_successive(candidates)
        for cluster, (_, nominal) in sorted(candidates, key=lambda c: -len(c[0])):
            _extend_with_price_changes(cluster, nominal, leftovers)
        kinds = {id(c): "normal" for c, _ in candidates}

        yearly_pool = [p for p in leftovers if p.category in YEARLY_CHANGE_CATEGORIES and p.amount >= YEARLY_CHANGE_MIN_AMOUNT]
        for chain in _yearly_with_price_change(yearly_pool):
            candidates.append((chain, ("yearly", 365.25)))
            kinds[id(chain)] = "yearly_change"
            leftovers = [p for p in leftovers if p not in chain]
        # short ones only where nothing else was found: a provider's first bills aren't a second contract
        if not candidates:
            for pair in _short_monthly([p for p in leftovers if p.category in CONTRACT_CATEGORIES]):
                candidates.append((pair, ("monthly", 30.44)))
                kinds[id(pair)] = "short"

        for cluster, freq in candidates:
            kind = kinds.get(id(cluster), "normal")
            events = _events(cluster)
            dates = [e[0].date for e in events]
            name, nominal = freq
            amounts = [p.amount for p in cluster]
            if kind == "normal" and name in ("half-yearly", "yearly") and (max(amounts) - min(amounts)) > 0.05 * max(amounts):
                continue  # only 2-3 data points: demand near-identical amounts
            last_amount = median(p.amount for p in events[-1])
            # walk back to the most recent price change (> 2%, ignoring FX noise below that)
            price_change = price_change_date = None
            i = len(events) - 1
            while i > 0 and abs(median(p.amount for p in events[i - 1]) / last_amount - 1) < 0.02:
                i -= 1
            if i > 0:
                before = median(p.amount for p in events[i - 1])
                if abs(last_amount - before) >= 0.2:
                    price_change = round((last_amount / before - 1) * 100, 1)
                    price_change_date = events[i][0].date
            # current price after a change, otherwise smooth out FX noise over the last 3 charges
            typical = round(last_amount if (price_change and abs(price_change) > 15) or kind == "yearly_change" else
                            median(p.amount for e in events[-3:] for p in e), 2)
            per_event = round(median(len(e) for e in events))
            monthly = typical * per_event * 30.44 / nominal
            last = dates[-1]
            next_expected = date.fromordinal(last.toordinal() + round(nominal))
            active = (reference - last).days <= nominal * 1.5 + 5

            tags = []
            if kind == "short":
                tags.append("short")
            if not active:
                tags.append("stopped")
            if price_change and price_change > 0 and (reference - price_change_date).days <= 183:
                tags.append("price up")
            if (reference - dates[0]).days <= nominal * 2.5 + 10:
                tags.append("new")
            if monthly < 15:
                tags.append("small")

            found.append(
                Recurring(
                    key=f"{merchant}|{name}|{dates[0].isoformat()}",  # stable id for the UI
                    merchant=merchant,
                    category=cluster[-1].category,
                    frequency=name,
                    interval_days=round(nominal, 1),
                    amount=typical,
                    per_event=per_event,
                    monthly_cost=round(monthly, 2),
                    yearly_cost=round(monthly * 12, 2),
                    first_date=dates[0].isoformat(),
                    last_date=last.isoformat(),
                    next_expected=next_expected.isoformat(),
                    occurrences=len(cluster),
                    active=active,
                    price_change_pct=price_change,
                    price_change_date=price_change_date.isoformat() if price_change_date else None,
                    tags=tags,
                    history=[{"id": p.id, "date": p.date.isoformat(), "amount": p.amount} for e in events for p in e],
                )
            )
    found.sort(key=lambda r: (not r.active, -r.yearly_cost))
    return found


MARK_MATCH_RANGE = (0.66, 1.5)  # same window as price-change detection
KNOWN_PRICE_TOLERANCE = 0.02


def _match_marks(items: list[Recurring], marks: list[dict]) -> None:
    """Attach each of your decisions to the detected item it belongs to: same merchant
    and frequency, closest amount within MARK_MATCH_RANGE. Each decision is used once."""
    pairs = []
    for item in items:
        for m in marks:
            if m["merchant"].lower() != item.merchant.lower() or m["frequency"] != item.frequency:
                continue
            ratio = item.amount / m["amount"] if m["amount"] else 0
            if MARK_MATCH_RANGE[0] <= ratio <= MARK_MATCH_RANGE[1]:
                pairs.append((abs(ratio - 1), id(item), item, m))
    used_items, used_marks = set(), set()
    for _, item_id, item, m in sorted(pairs, key=lambda p: p[0]):
        if item_id in used_items or m["id"] in used_marks:
            continue
        used_items.add(item_id)
        used_marks.add(m["id"])
        item.mark_id = m["id"]
        item.status = m["status"]
        item.marked_at = m["marked_at"]
        item.marked_amount = m["amount"]


def _apply_alerts(conn: sqlite3.Connection, item: Recurring) -> None:
    if item.status == "cancelled" and item.marked_at:
        # any charge from this merchant at a similar amount after the cancellation date
        lo, hi = MARK_MATCH_RANGE
        ref = item.marked_amount or item.amount
        rows = conn.execute(
            """SELECT date, -amount_cents / 100.0 AS amount FROM transactions
               WHERE lower(merchant) = lower(?) AND amount_cents < 0 AND date > ?
                 AND -amount_cents / 100.0 BETWEEN ? AND ? ORDER BY date""",
            (item.merchant, item.marked_at, ref * lo, ref * hi),
        ).fetchall()
        item.charges_after_cancel = [{"date": r["date"], "amount": r["amount"]} for r in rows]
        if rows:
            item.alert = "charged_after_cancel"
    elif item.status == "known" and item.marked_amount:
        if abs(item.amount / item.marked_amount - 1) > KNOWN_PRICE_TOLERANCE:
            item.alert = "price_changed"


def detect_from_db(conn: sqlite3.Connection) -> list[Recurring]:
    rows = conn.execute(
        """SELECT t.id, t.date, t.amount_cents, t.merchant, c.name AS category
           FROM transactions t LEFT JOIN categories c ON c.id = t.category_id
           WHERE t.amount_cents < 0 AND (c.kind IS NULL OR c.kind = 'expense')
             AND t.tx_type NOT IN ('cash')"""
    ).fetchall()
    if not rows:
        return []
    # "Salt Mobile SA" / "Salt Mobile Sa": exports spell the same merchant differently over the years
    by_key: dict[str, list[Payment]] = {}
    latest_name: dict[str, tuple[str, str]] = {}
    for r in rows:
        key = r["merchant"].strip().lower()
        by_key.setdefault(key, []).append(
            Payment(r["id"], date.fromisoformat(r["date"]), -r["amount_cents"] / 100, r["category"])
        )
        if key not in latest_name or r["date"] >= latest_name[key][0]:
            latest_name[key] = (r["date"], r["merchant"])
    by_merchant = {latest_name[k][1]: v for k, v in by_key.items()}
    # "today" = newest imported transaction, so old exports don't look like stopped subscriptions
    reference = date.fromisoformat(conn.execute("SELECT max(date) FROM transactions").fetchone()[0])
    result = detect(by_merchant, reference)
    marks = [dict(r) for r in conn.execute("SELECT * FROM recurring_marks")]
    _match_marks(result, marks)
    for item in result:
        _apply_alerts(conn, item)
    result.sort(key=lambda r: (r.alert is None, not r.active, -r.yearly_cost))
    return result


# ---------------------------------------------------------------- services view

DIGITAL_CATEGORY = "Subscriptions & Digital"
WINDOW_DAYS = 365
IRREGULAR_MIN_CHARGES = 6
IRREGULAR_MIN_MONTHS = 4
IRREGULAR_MIN_UNEXPLAINED = 0.5  # share of the 12-month spend not covered by an active rhythm


def service_key(merchant: str) -> str:
    """"SubscribeStar" and "Subscribestar" are the same service."""
    return merchant.strip().lower()


def services_overview(conn: sqlite3.Connection, items: list[Recurring] | None = None) -> dict:
    """Totals per service over the last 12 months, plus digital services that are paid
    often but without a fixed rhythm (Twitch bits, varying Patreon pledges, ...)."""
    newest = conn.execute("SELECT max(date) FROM transactions").fetchone()[0]
    if not newest:
        return {"window_from": None, "window_until": None, "services": {}, "irregular": [], "digital": None}
    until = date.fromisoformat(newest)
    since = date.fromordinal(until.toordinal() - WINDOW_DAYS + 1).isoformat()
    if items is None:
        items = detect_from_db(conn)

    rows = conn.execute(
        """SELECT t.id, t.date, -t.amount_cents / 100.0 AS amount, t.merchant, c.name AS category
           FROM transactions t LEFT JOIN categories c ON c.id = t.category_id
           WHERE t.amount_cents < 0 AND (c.kind IS NULL OR c.kind = 'expense') AND t.date >= ?
           ORDER BY t.date""",
        (since,),
    ).fetchall()

    recurring_keys = {service_key(i.merchant) for i in items}
    explained_ids = {h["id"] for i in items if i.active and i.status != "ignored" for h in i.history}

    by_service: dict[str, list] = {}
    for r in rows:
        by_service.setdefault(service_key(r["merchant"]), []).append(r)

    services = {}
    irregular = []
    digital_total = 0.0
    digital_services = set()
    for key, charges in by_service.items():
        total = round(sum(c["amount"] for c in charges), 2)
        if key in recurring_keys:
            services[key] = {"total": total, "n": len(charges)}
        digital = [c for c in charges if c["category"] == DIGITAL_CATEGORY]
        if digital:
            digital_total += sum(c["amount"] for c in digital)
            digital_services.add(key)
        if len(digital) < IRREGULAR_MIN_CHARGES:
            continue
        months = {c["date"][:7] for c in digital}
        d_total = sum(c["amount"] for c in digital)
        unexplained = sum(c["amount"] for c in digital if c["id"] not in explained_ids)
        if len(months) < IRREGULAR_MIN_MONTHS or unexplained / d_total < IRREGULAR_MIN_UNEXPLAINED:
            continue
        names: dict[str, int] = {}
        for c in digital:
            names[c["merchant"]] = names.get(c["merchant"], 0) + 1
        irregular.append(
            {
                "key": key,
                "merchant": max(names, key=names.get),
                "merchants": sorted(names),
                "category": DIGITAL_CATEGORY,
                "n": len(digital),
                "months": len(months),
                "total": round(d_total, 2),
                "per_month": round(d_total / 12, 2),
                "typical": round(median(c["amount"] for c in digital), 2),
                "first_date": digital[0]["date"],
                "last_date": digital[-1]["date"],
                "history": [{"id": c["id"], "date": c["date"], "amount": c["amount"]} for c in digital],
            }
        )
    irregular.sort(key=lambda x: -x["total"])
    return {
        "window_from": since,
        "window_until": newest,
        "services": services,
        "irregular": irregular,
        "digital": {
            "total": round(digital_total, 2),
            "services": len(digital_services),
            "irregular_total": round(sum(x["total"] for x in irregular), 2),
        },
    }
