"""Currencies: EUR files converted with daily rates, switching the main currency and back. Made-up data;
the rate download is replaced by fixed rates, so these tests never go online."""

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import fx

# units per EUR; no rates on the weekend 2026-10-03/04, like the real ECB
RATES = {
    "2026-10-01": {"CHF": 0.94, "USD": 1.10},
    "2026-10-02": {"CHF": 0.93, "USD": 1.11},
    "2026-10-05": {"CHF": 0.95, "USD": 1.12},
}

EUR_CSV = b"""Date,Description,Amount,Currency
2026-10-01,REWE MUENCHEN,-47.00,EUR
2026-10-04,DB VERTRIEB,-93.00,EUR
2026-10-05,GEHALT MUSTER GMBH,1900.00,EUR
"""

CHF_CSV = b"""Date,Description,Amount,Currency
2026-10-02,MIGROS BERN,-93.00,CHF
"""


@pytest.fixture
def calls(monkeypatch):
    log = []

    def fake_fetch(start, end, currencies):
        log.append((start, end, sorted(currencies)))
        days = {d: {c: r[c] for c in currencies if c in r} for d, r in RATES.items() if start <= d <= end}
        return days

    monkeypatch.setattr(fx, "_fetch", fake_fetch)
    return log


@pytest.fixture
def client(tmp_path, monkeypatch, calls):
    monkeypatch.setenv("FINANCE_DB", str(tmp_path / "test.db"))
    from app.main import app

    with TestClient(app) as c:
        yield c


def import_csv(client, name, content, account):
    r = client.post("/api/import", files=[("files", (name, content, "text/csv"))]).json()[0]
    if not r.get("needs_mapping"):
        return r
    mapping = {**r["preview"]["guess"], "delimiter": ",", "header_row": 0, "account_name": account, "account_kind": "bank"}
    return client.post(
        "/api/import/formats",
        files={"file": (name, content, "text/csv")},
        data={"name": account, "mapping": json.dumps(mapping)},
    ).json()


def by_merchant(client):
    return {t["merchant"]: t for t in client.get("/api/transactions").json()}


def test_eur_file_is_converted_to_chf(client, calls):
    res = import_csv(client, "eur.csv", EUR_CSV, "German bank")
    assert res["new"] == 3 and res["fx_pending"] == 0 and res["currency"] == "EUR"
    assert len(calls) == 1 and calls[0][2] == ["CHF"]  # only CHF needed: EUR is the base

    t = by_merchant(client)
    rewe = t["Rewe Muenchen"]
    assert rewe["amount"] == -44.18  # 47.00 EUR x 0.94
    assert rewe["account_amount"] == -47.0 and rewe["account_currency"] == "EUR" and not rewe["fx_pending"]
    # Sunday: the Friday rate (0.93)
    assert t["Deutsche Bahn"]["amount"] == -86.49

    # the same rates are not downloaded twice
    import_csv(client, "eur.csv", EUR_CSV, "German bank")
    assert len(calls) == 1


def test_switch_main_currency_and_back(client, calls):
    import_csv(client, "eur.csv", EUR_CSV, "German bank")
    import_csv(client, "chf.csv", CHF_CSV, "Swiss bank")
    before = {m: t["amount"] for m, t in by_merchant(client).items()}

    s = client.put("/api/currency", json={"main": "EUR"}).json()
    assert s["main"] == "EUR" and s["pending"] == 0
    t = by_merchant(client)
    assert t["Rewe Muenchen"]["amount"] == -47.0  # EUR shown as it was paid
    assert t["Migros"]["amount"] == -100.0  # 93 CHF / 0.93
    assert client.get("/api/summary", params={"month": "2026-10"}).json()["totals"]["income"] == 1900.0

    client.put("/api/currency", json={"main": "CHF"})
    after = {m: t["amount"] for m, t in by_merchant(client).items()}
    assert after == before  # back to exactly the same numbers
    assert by_merchant(client)["Migros"]["amount"] == -93.0


def test_offline_import_is_converted_later(client, monkeypatch):
    def offline(*a):
        raise fx.RatesUnavailable("no internet")

    import_csv(client, "chf.csv", CHF_CSV, "Swiss bank")  # CHF only: works offline anyway
    real = fx._fetch
    monkeypatch.setattr(fx, "_fetch", offline)
    res = import_csv(client, "eur.csv", EUR_CSV, "German bank")
    assert res["new"] == 3 and res["fx_pending"] == 3 and "no internet" in res["fx_error"]
    t = by_merchant(client)["Rewe Muenchen"]
    assert t["fx_pending"] and t["amount"] == -47.0  # kept unconverted, marked
    assert client.get("/api/currency").json()["pending"] == 3

    # switching needs CHF rates for the Migros purchase: offline that fails and changes nothing
    r = client.put("/api/currency", json={"main": "EUR"})
    assert r.status_code == 503 and client.get("/api/currency").json()["main"] == "CHF"

    monkeypatch.setattr(fx, "_fetch", real)  # back online (the fake rates)
    s = client.post("/api/currency/rates").json()
    assert s["pending"] == 0 and by_merchant(client)["Rewe Muenchen"]["amount"] == -44.18


def test_chf_only_never_downloads(client, calls):
    import_csv(client, "chf.csv", CHF_CSV, "Swiss bank")
    assert calls == []


def test_currency_symbols_and_unknown_codes():
    assert fx.normalize("€") == "EUR" and fx.normalize("Fr.") == "CHF" and fx.normalize(" usd ") == "USD"
    assert fx.normalize("") is None


def test_rate_lookup_falls_back_to_last_working_day():
    class Conn:
        def execute(self, *_):
            return [{"date": "2026-10-02", "currency": "CHF", "per_eur": 0.93}]

    r = fx._Rates(Conn())
    assert r.per_eur("CHF", "2026-10-04") == 0.93
    far = (date(2026, 10, 2) + timedelta(days=fx.LOOKBACK_DAYS + 1)).isoformat()
    assert r.per_eur("CHF", far) is None  # too old: better marked than wrong
