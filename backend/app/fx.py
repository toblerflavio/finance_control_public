"""Currencies: everything is shown in one main currency (CHF by default, or EUR, ...).

Each transaction keeps what really happened on its account (account_amount_cents in `currency`).
amount_cents, which every page calculates with, is that amount in the main currency, converted
with the official daily rate of the European Central Bank for the transaction's day (the last
working day before, on weekends and holidays). Switching the main currency recalculates
amount_cents from the untouched account amounts, so switching back gives the same numbers again.

Rates come from Frankfurter (https://frankfurter.dev, free, based on the ECB). Only currencies
and dates are sent, never amounts or anything else. They're stored, so this happens once per period.
"""

import json
import sqlite3
import urllib.request
from collections import defaultdict
from datetime import date, timedelta

from .db import get_setting, set_setting

SETTING_MAIN = "main_currency"
DEFAULT_MAIN = "CHF"
MAIN_CHOICES = ["CHF", "EUR", "USD", "GBP"]
API = "https://api.frankfurter.dev/v1"
LOOKBACK_DAYS = 10  # weekends and holidays: use the last rate up to this many days before
TIMEOUT = 15

# currencies the ECB publishes daily rates for; others stay unconverted (and marked)
ECB_CURRENCIES = {
    "AUD", "BGN", "BRL", "CAD", "CHF", "CNY", "CZK", "DKK", "EUR", "GBP", "HKD", "HUF", "IDR", "ILS", "INR", "ISK",
    "JPY", "KRW", "MXN", "MYR", "NOK", "NZD", "PHP", "PLN", "RON", "SEK", "SGD", "THB", "TRY", "USD", "ZAR",
}

# what exports write instead of the ISO code
ALIASES = {"FR.": "CHF", "SFR": "CHF", "SFR.": "CHF", "€": "EUR", "EURO": "EUR", "$": "USD", "US$": "USD", "£": "GBP"}


class RatesUnavailable(RuntimeError):
    pass


def normalize(code: str | None) -> str | None:
    c = (code or "").strip().upper()
    if not c:
        return None
    return ALIASES.get(c, c[:3])


def main_currency(conn: sqlite3.Connection) -> str:
    return get_setting(conn, SETTING_MAIN) or DEFAULT_MAIN


# ---------------------------------------------------------------- rates

def _fetch(start: str, end: str, currencies: list[str]) -> dict[str, dict[str, float]]:
    """{date: {currency: units per 1 EUR}} from the ECB via Frankfurter."""
    url = f"{API}/{start}..{end}?base=EUR&symbols={','.join(sorted(currencies))}"
    req = urllib.request.Request(url, headers={"User-Agent": "finance-control"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
            data = json.load(res)
    except Exception as e:  # offline, timeout, service down
        raise RatesUnavailable(f"Couldn't download exchange rates ({e.__class__.__name__}). Check your internet connection.") from e
    return data.get("rates") or {}


def _dates_needed(conn: sqlite3.Connection, main: str) -> dict[str, set[str]]:
    """Currency -> the days for which its rate is needed to show everything in `main`."""
    out: dict[str, set[str]] = defaultdict(set)
    rows = conn.execute("SELECT DISTINCT currency, date FROM transactions WHERE currency != ?", (main,)).fetchall()
    for r in rows:
        out[r["currency"]].add(r["date"])
        if main != "EUR":  # cross rates go through EUR, so the main currency needs that day too
            out[main].add(r["date"])
    out.pop("EUR", None)  # EUR is the base: always 1
    return out


def update_rates(conn: sqlite3.Connection, main: str | None = None) -> int:
    """Download the rates still missing for the transactions' currencies and days (one request).
    Returns how many rates were stored; 0 without a request when everything is there."""
    main = main or main_currency(conn)
    rates = _Rates(conn)
    today = date.today().isoformat()
    missing: dict[str, list[str]] = {}
    for cur, days in _dates_needed(conn, main).items():
        if cur not in ECB_CURRENCIES:
            continue
        lacking = sorted(d for d in days if d <= today and rates.per_eur(cur, d) is None)
        if lacking:
            missing[cur] = lacking
    if not missing:
        return 0
    start = (date.fromisoformat(min(d[0] for d in missing.values())) - timedelta(days=LOOKBACK_DAYS)).isoformat()
    end = max(d[-1] for d in missing.values())
    stored = 0
    for day, by_cur in _fetch(start, end, list(missing)).items():
        for cur, rate in by_cur.items():
            conn.execute(
                "INSERT INTO fx_rates(date, currency, per_eur) VALUES (?, ?, ?) "
                "ON CONFLICT(date, currency) DO UPDATE SET per_eur = excluded.per_eur",
                (day, cur, rate),
            )
            stored += 1
    return stored


class _Rates:
    """Looks up 'units per EUR' for a currency on a day, falling back to the last earlier rate."""

    def __init__(self, conn: sqlite3.Connection):
        self.by_cur: dict[str, list[tuple[str, float]]] = defaultdict(list)
        for r in conn.execute("SELECT date, currency, per_eur FROM fx_rates ORDER BY date"):
            self.by_cur[r["currency"]].append((r["date"], r["per_eur"]))

    def per_eur(self, cur: str, day: str) -> float | None:
        if cur == "EUR":
            return 1.0
        series = self.by_cur.get(cur)
        if not series:
            return None
        # binary search for the last date <= day
        lo, hi = 0, len(series)
        while lo < hi:
            mid = (lo + hi) // 2
            if series[mid][0] <= day:
                lo = mid + 1
            else:
                hi = mid
        if lo == 0:
            return None
        found_day, rate = series[lo - 1]
        if (date.fromisoformat(day) - date.fromisoformat(found_day)).days > LOOKBACK_DAYS:
            return None
        return rate

    def convert(self, cents: int, cur: str, main: str, day: str) -> int | None:
        if cur == main:
            return cents
        a, b = self.per_eur(cur, day), self.per_eur(main, day)
        if a is None or b is None:
            return None
        return round(cents / a * b)


def recalculate(conn: sqlite3.Connection, main: str | None = None) -> int:
    """Sets amount_cents of every transaction from its account amount. Returns how many still lack a rate
    (they keep their unconverted amount and are marked, until the rates can be downloaded)."""
    main = main or main_currency(conn)
    rates = _Rates(conn)
    pending = 0
    # rows written without an account amount (older code, tests) count as already being in their currency
    conn.execute("UPDATE transactions SET account_amount_cents = amount_cents WHERE account_amount_cents IS NULL")
    rows = conn.execute("SELECT id, date, account_amount_cents, currency, amount_cents, fx_pending FROM transactions").fetchall()
    for r in rows:
        value = rates.convert(r["account_amount_cents"], r["currency"], main, r["date"])
        missing = value is None
        if missing:
            pending += 1
            value = r["account_amount_cents"]
        if value != r["amount_cents"] or int(missing) != r["fx_pending"]:
            conn.execute("UPDATE transactions SET amount_cents = ?, fx_pending = ? WHERE id = ?", (value, int(missing), r["id"]))
    return pending


def after_import(conn: sqlite3.Connection) -> dict:
    """Convert new transactions in other currencies. Without internet they're kept unconverted and marked."""
    error = None
    try:
        update_rates(conn)
    except RatesUnavailable as e:
        error = str(e)
    return {"fx_pending": recalculate(conn), "fx_error": error}


def set_main(conn: sqlite3.Connection, main: str) -> int:
    """Switch the main currency. Fails (and changes nothing) if needed rates can't be downloaded."""
    if main not in MAIN_CHOICES:
        raise ValueError(f"main currency must be one of {', '.join(MAIN_CHOICES)}")
    update_rates(conn, main)  # raises RatesUnavailable before anything is changed
    set_setting(conn, SETTING_MAIN, main)
    return recalculate(conn, main)


def status(conn: sqlite3.Connection) -> dict:
    main = main_currency(conn)
    rows = conn.execute(
        "SELECT currency, COUNT(*) AS n, SUM(fx_pending) AS pending FROM transactions GROUP BY currency ORDER BY n DESC"
    ).fetchall()
    last = conn.execute("SELECT MAX(date) FROM fx_rates").fetchone()[0]
    return {
        "main": main,
        "choices": MAIN_CHOICES,
        "currencies": [{"currency": r["currency"], "n": r["n"], "pending": r["pending"] or 0} for r in rows],
        "pending": sum((r["pending"] or 0) for r in rows),
        "rates_until": last,
    }
