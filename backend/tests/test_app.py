from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.parsers import parse, parse_chf
from app.recurring import Payment, detect

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FINANCE_DB", str(tmp_path / "test.db"))
    from app.main import app

    with TestClient(app) as c:
        yield c


def upload(client, name):
    with open(FIXTURES / name, "rb") as f:
        return client.post("/api/import", files=[("files", (name, f.read(), "text/csv"))]).json()[0]


# ---------------------------------------------------------------- parsing

def test_parse_chf():
    assert parse_chf("4'228.27") == 422827
    assert parse_chf("0.50") == 50
    assert parse_chf("10.700") == 1070
    assert parse_chf("-373.200") == -37320
    assert parse_chf("") is None


def test_parse_sgkb_account():
    result = parse((FIXTURES / "sgkb_account.csv").read_bytes())
    assert result.format == "sgkb_account"
    txs = result.transactions
    assert len(txs) == 15
    by_merchant = {t.merchant: t for t in txs}
    assert by_merchant["Burger King Bern"].amount_cents == -1890
    assert by_merchant["Burger King Bern"].date == "2026-11-16"  # valuta, not booking date
    assert by_merchant["Muster Software AG"].amount_cents == 580000
    assert by_merchant["Muster Software AG"].tx_type == "incoming"
    assert by_merchant["Coop"].tx_type == "card"
    assert by_merchant["avec"].amount_cents == -1250
    assert by_merchant["Helsana Versicherungen AG"].tx_type == "payment"
    assert by_merchant["Viseca"].tx_type == "direct_debit"
    assert by_merchant["TWINT to Anna"].tx_type == "p2p_out"
    assert by_merchant["TWINT from Max Muster"].amount_cents == 1500
    assert by_merchant["Transfer to own account"].tx_type == "own_transfer"
    # two identical Migros purchases on the same day stay two transactions
    assert len({t.external_id for t in txs}) == 15


def test_parse_viseca_card():
    result = parse((FIXTURES / "viseca_card.csv").read_bytes())
    assert result.format == "viseca_card"
    assert result.skipped == 1  # pending Netflix row
    txs = {t.external_id: t for t in result.transactions}
    assert txs["TRX0001"].amount_cents == -1320
    assert txs["TRX0001"].orig_amount_cents == -1500 and txs["TRX0001"].orig_currency == "USD"
    assert txs["TRX0001"].date == "2026-10-01"
    assert txs["TRX0006"].amount_cents == 51235
    assert txs["TRX0006"].tx_type == "card_payment"


def test_unknown_format_is_rejected(client):
    res = client.post("/api/import", files=[("files", ("x.csv", b"a,b,c\n1,2,3\n", "text/csv"))]).json()[0]
    assert res["ok"] is False


# ---------------------------------------------------------------- import + categorization

def test_import_is_idempotent(client):
    first = upload(client, "sgkb_account.csv")
    assert first["new"] == 15 and first["duplicates"] == 0
    second = upload(client, "sgkb_account.csv")
    assert second["new"] == 0 and second["duplicates"] == 15


def test_default_categories(client):
    upload(client, "sgkb_account.csv")
    upload(client, "viseca_card.csv")
    cats = {t["merchant"]: t["category"] for t in client.get("/api/transactions").json()}
    assert cats["Migros"] == "Groceries"
    assert cats["avec"] == "Groceries"
    assert cats["Burger King Bern"] == "Restaurants & Takeaway"
    assert cats["Just Eat"] == "Restaurants & Takeaway"
    assert cats["Helsana Versicherungen AG"] == "Health & Insurance"
    assert cats["Swisscom"] == "Telecom & Internet"
    # an employer the rules don't know: plain income until you add a rule for it
    assert cats["Muster Software AG"] == "Other Income"
    assert cats["Viseca"] == "Credit Card Bill"
    assert cats["Card payment received"] == "Credit Card Bill"
    assert cats["Transfer to own account"] == "Savings & Pension"
    assert cats["HäschCash round-up"] == "Savings & Pension"
    assert cats["Cash withdrawal"] == "Cash Withdrawals"
    assert cats["Google"] == "Donations"
    assert cats["Patreon"] == "Subscriptions & Digital"


def test_summary_excludes_transfers(client):
    upload(client, "sgkb_account.csv")
    s = client.get("/api/summary", params={"month": "2026-10"}).json()
    # October: salary in; card bill, own transfer -> ignored; Swisscom is the only expense
    assert s["totals"]["income"] == 5800.00
    assert s["totals"]["expenses"] == 64.90


def test_remember_category_creates_rule(client):
    upload(client, "sgkb_account.csv")
    cats = {c["name"]: c["id"] for c in client.get("/api/categories").json()}
    txs = client.get("/api/transactions", params={"merchant": "Migros"}).json()
    assert len(txs) == 2
    client.patch(f"/api/transactions/{txs[0]['id']}", json={"category_id": cats["Hobbies & Games"], "remember": True})
    after = client.get("/api/transactions", params={"merchant": "Migros"}).json()
    assert {t["category"] for t in after} == {"Hobbies & Games"}
    # and it sticks for future imports
    rules = client.get("/api/rules").json()
    assert rules[0]["match_type"] == "merchant" and rules[0]["pattern"] == "Migros"


def test_manual_category_survives_rule_changes(client):
    upload(client, "sgkb_account.csv")
    cats = {c["name"]: c["id"] for c in client.get("/api/categories").json()}
    tx = client.get("/api/transactions", params={"merchant": "Swisscom"}).json()[0]
    client.patch(f"/api/transactions/{tx['id']}", json={"category_id": cats["Other Expenses"]})
    client.post("/api/rules", json={"pattern": "swisscom", "category_id": cats["Shopping & Clothing"]})
    tx = client.get("/api/transactions", params={"merchant": "Swisscom"}).json()[0]
    assert tx["category"] == "Other Expenses"



def test_rule_with_amount_limit(client):
    upload_bytes(client, card_csv([("Fuelstop", "2026-03-01", 12.5), ("Fuelstop", "2026-03-05", 40.0), ("Fuelstop", "2026-03-09", 85.3)]))
    cats = {c["name"]: c["id"] for c in client.get("/api/categories").json()}
    body = {"pattern": "fuelstop", "category_id": cats["Car & Parking"], "amount_min_cents": 4000}
    assert client.post("/api/rules/preview", json=body).json()["matches"] == 2
    client.post("/api/rules", json=body)
    by_amount = {t["amount"]: t["category"] for t in client.get("/api/transactions", params={"merchant": "Fuelstop"}).json()}
    assert by_amount[-40.0] == by_amount[-85.3] == "Car & Parking" and by_amount[-12.5] != "Car & Parking"
    # "apply to all of this merchant" doesn't remove the amount rule, and the amount rule still wins
    small = next(t for t in client.get("/api/transactions", params={"merchant": "Fuelstop"}).json() if t["amount"] == -12.5)
    client.patch(f"/api/transactions/{small['id']}", json={"category_id": cats["Other Expenses"], "remember": True})
    by_amount = {t["amount"]: t["category"] for t in client.get("/api/transactions", params={"merchant": "Fuelstop"}).json()}
    assert by_amount == {-12.5: "Other Expenses", -40.0: "Car & Parking", -85.3: "Car & Parking"}


def test_merchant_rule_beats_text_rule_of_same_length(client):
    upload_bytes(client, card_csv([("Fuelstop", "2026-03-01", 12.5)]))
    cats = {c["name"]: c["id"] for c in client.get("/api/categories").json()}
    client.post("/api/rules", json={"pattern": "fuelstop", "category_id": cats["Groceries"]})
    tx = client.get("/api/transactions", params={"merchant": "Fuelstop"}).json()[0]
    client.patch(f"/api/transactions/{tx['id']}", json={"category_id": cats["Other Expenses"], "remember": True})
    assert client.get("/api/transactions", params={"merchant": "Fuelstop"}).json()[0]["category"] == "Other Expenses"


def test_rule_amount_limits_must_be_ordered(client):
    cats = {c["name"]: c["id"] for c in client.get("/api/categories").json()}
    r = client.post("/api/rules", json={"pattern": "x", "category_id": cats["Groceries"], "amount_min_cents": 5000, "amount_max_cents": 1000})
    assert r.status_code == 400


def test_summary_lists_all_merchants(client):
    names = [f"Shop {c}" for c in "ABCDEFGHIJKL"]  # more than the old top 10
    upload_bytes(client, card_csv([(n, "2026-03-01", 10.0 + i) for i, n in enumerate(names)]))
    merchants = client.get("/api/summary", params={"month": "2026-03"}).json()["merchants"]
    assert [m["merchant"] for m in merchants] == names[::-1]


def test_merchant_spelling_follows_existing_one(client):
    upload_bytes(client, card_csv([("StreamFlix", "2026-03-01", 5.0)]))
    upload_bytes(client, card_csv([("STREAMFLIX", "2026-04-01", 5.0), ("ACME SERVICES AG", "2026-04-03", 335.0)]))
    names = {t["merchant"] for t in client.get("/api/transactions").json()}
    assert "StreamFlix" in names and "Streamflix" not in names
    assert "Acme Services AG" in names


def test_unify_merchant_spellings_migration(client):
    from app.db import _unify_merchant_spellings, session

    upload_bytes(client, card_csv([("Sunrise GmbH", "2026-03-01", 50.0)]))
    with session() as conn:
        conn.execute("UPDATE transactions SET merchant = 'Sunrise Gmbh'")
        for m in ("Sunrise GmbH", "Sunrise Gmbh"):
            conn.execute("INSERT INTO recurring_marks(merchant, frequency, amount, status, marked_at) VALUES (?, 'monthly', 50, 'cancelled', '2026-04-01')", (m,))
        _unify_merchant_spellings(conn)
        assert [r[0] for r in conn.execute("SELECT DISTINCT merchant FROM transactions")] == ["Sunrise GmbH"]
        assert [r[0] for r in conn.execute("SELECT merchant FROM recurring_marks")] == ["Sunrise GmbH"]


# ---------------------------------------------------------------- recurring detection

def _monthly(merchant, amount, start, n, jitter=(0, 2, -1, 1, 0, 3)):
    return [
        Payment(i, start + timedelta(days=round(30.44 * i) + jitter[i % len(jitter)]), amount, "Subs")
        for i in range(n)
    ]


def test_detects_monthly_subscription_and_price_increase():
    start = date(2026, 1, 5)
    payments = _monthly("Netflix", 15.90, start, 5) + [Payment(99, start + timedelta(days=152), 18.90, "Subs")]
    found = detect({"Netflix": payments}, reference=date(2026, 6, 20))
    assert len(found) == 1
    r = found[0]
    assert r.frequency == "monthly"
    assert r.active
    assert r.price_change_pct and r.price_change_pct > 10
    assert "price up" in r.tags


def test_separates_subscriptions_by_amount():
    start = date(2026, 1, 1)
    payments = _monthly("Patreon", 3.00, start, 4) + _monthly("Patreon", 12.00, start, 4)
    found = detect({"Patreon": payments}, reference=date(2026, 4, 5))
    assert sorted(r.amount for r in found) == [3.0, 12.0]


def test_same_day_double_charge_counts_twice():
    start = date(2026, 1, 2)
    payments = _monthly("SubscribeStar", 5.85, start, 4) + [
        Payment(100 + p.id, p.date, p.amount, p.category) for p in _monthly("SubscribeStar", 5.85, start, 4)
    ]
    (r,) = detect({"SubscribeStar": payments}, reference=date(2026, 4, 5))
    assert r.per_event == 2
    assert round(r.monthly_cost, 1) == 11.7


def test_irregular_purchases_are_not_recurring():
    days = [0, 3, 11, 12, 30, 33, 51, 70, 71, 95]
    payments = [Payment(i, date(2026, 1, 1) + timedelta(days=d), 40 + i % 3, "Groceries") for i, d in enumerate(days)]
    assert detect({"Migros": payments}, reference=date(2026, 4, 10)) == []


def test_stopped_subscription():
    payments = _monthly("Spotify", 12.95, date(2025, 1, 1), 6)
    (r,) = detect({"Spotify": payments}, reference=date(2026, 1, 1))
    assert not r.active and "stopped" in r.tags


def test_yearly():
    payments = [Payment(1, date(2024, 3, 10), 99.0, "x"), Payment(2, date(2025, 3, 12), 99.0, "x")]
    (r,) = detect({"Domain": payments}, reference=date(2025, 6, 1))
    assert r.frequency == "yearly" and r.monthly_cost == pytest.approx(8.25, abs=0.01)


def test_big_price_increase_is_one_subscription():
    start = date(2026, 1, 3)
    payments = _monthly("Netflix", 15.90, start, 6) + [
        Payment(100 + p.id, p.date, 18.90, "Subs") for p in _monthly("Netflix", 18.90, start + timedelta(days=183), 5)
    ]
    (r,) = detect({"Netflix": payments}, reference=date(2026, 11, 10))
    assert r.active and r.amount == 18.90
    assert r.occurrences == 11
    assert "price up" in r.tags


# ---------------------------------------------------------------- recurring decisions (API)

VISECA_HEADER = (
    "TransactionId,CardId,Date,ValutaDate,Amount,Currency,OriginalAmount,OriginalCurrency,"
    "MerchantName,MerchantPlace,MerchantCountry,StateType,Details,Type,Exchange Rate\n"
)


def card_csv(charges: list[tuple[str, str, float]]) -> bytes:
    rows = [
        f"TRX-{m}-{d},4000XX,{d} 10:00:00,{d} 00:00:00,{a:.3f},CHF,{a:.3f},CHF,{m},,,BOOKED,{m.upper()},merchant,1.0"
        for m, d, a in charges
    ]
    return (VISECA_HEADER + "\n".join(rows) + "\n").encode()


def upload_bytes(client, content: bytes):
    return client.post("/api/import", files=[("files", ("Transactions_x.csv", content, "text/csv"))]).json()[0]


def monthly_dates(start: date, n: int) -> list[str]:
    return [(start + timedelta(days=round(30.44 * i))).isoformat() for i in range(n)]


def get_item(client, merchant):
    return next(r for r in client.get("/api/recurring").json() if r["merchant"] == merchant)


def mark(client, item, status, when=None):
    body = {"merchant": item["merchant"], "frequency": item["frequency"], "amount": item["amount"],
            "status": status, "mark_id": item["mark_id"], "date": when}
    assert client.put("/api/recurring/mark", json=body).status_code == 200


def test_cancelled_then_charged_again_is_flagged(client):
    upload_bytes(client, card_csv([("Spotify", d, 12.95) for d in monthly_dates(date(2026, 1, 7), 6)]))
    item = get_item(client, "Spotify")
    mark(client, item, "cancelled", "2026-06-10")
    item = get_item(client, "Spotify")
    assert item["status"] == "cancelled" and item["alert"] is None

    # next export: Spotify charged again in July -> cancellation didn't work
    upload_bytes(client, card_csv([("Spotify", "2026-07-07", 12.95)]))
    item = get_item(client, "Spotify")
    assert item["status"] == "cancelled"
    assert item["alert"] == "charged_after_cancel"
    assert item["charges_after_cancel"] == [{"date": "2026-07-07", "amount": 12.95}]

    # "cancelled again" with a later date clears the alert
    mark(client, item, "cancelled", "2026-07-08")
    assert get_item(client, "Spotify")["alert"] is None


def test_decisions_survive_price_changes(client):
    dates = monthly_dates(date(2026, 1, 3), 10)
    upload_bytes(client, card_csv([("Netflix", d, 15.90) for d in dates[:6]] + [("Patreon", d, 8.49) for d in dates[:6]]))
    mark(client, get_item(client, "Netflix"), "known")
    mark(client, get_item(client, "Patreon"), "ignored")

    # Netflix raises its price, Patreon drifts with the exchange rate
    upload_bytes(client, card_csv([("Netflix", d, 18.90) for d in dates[6:]] + [("Patreon", d, 8.53) for d in dates[6:]]))
    netflix = get_item(client, "Netflix")
    assert netflix["status"] == "known" and netflix["alert"] == "price_changed"
    assert get_item(client, "Patreon")["status"] == "ignored"

    # confirming again stores the new price
    mark(client, netflix, "known")
    assert get_item(client, "Netflix")["alert"] is None


def test_savings_in_and_out(client):
    upload(client, "sgkb_account.csv")
    s = client.get("/api/summary", params={"month": "2026-10"}).json()
    t = s["totals"]
    assert t["saved"] > 0
    assert t["savings"] == round(t["saved"] - t["withdrawn"], 2)
    assert "Internal Transfer" not in {c["name"] for c in client.get("/api/categories").json()}
    cats = {c["name"]: c["id"] for c in client.get("/api/categories").json()}
    assert s["savings_category_id"] == cats["Savings & Pension"]


def test_migrates_internal_transfer_into_savings(tmp_path, monkeypatch):
    import sqlite3

    from app import db

    path = tmp_path / "old.db"
    monkeypatch.setenv("FINANCE_DB", str(path))
    conn = sqlite3.connect(path)
    conn.executescript(db.SCHEMA)
    conn.execute("INSERT INTO categories(name, kind) VALUES ('Savings & Pension', 'savings'), ('Internal Transfer', 'transfer')")
    conn.execute("INSERT INTO accounts(name, kind) VALUES ('SGKB Account', 'bank')")
    conn.execute("INSERT INTO imports(filename, format, account_id, rows_new, rows_dup) VALUES ('x.csv', 'sgkb_account', 1, 2, 0)")
    conn.execute(
        """INSERT INTO transactions(account_id, import_id, external_id, date, merchant, raw_text, amount_cents, tx_type,
                                    category_id, category_source)
           VALUES (1, 1, 'a', '2026-06-26', 'Transfer to own account', 'Übertrag auf', -725800, 'own_transfer', 2, 'manual'),
                  (1, 1, 'b', '2026-06-27', 'Transfer from own account', 'Übertrag von', 100000, 'own_transfer', 2, 'rule')"""
    )
    conn.execute("INSERT INTO rules(pattern, match_type, category_id, priority, source) VALUES ('Transfer to own account', 'merchant', 2, 0, 'user')")
    conn.commit()
    conn.close()

    db.init_db()
    with db.session() as c:
        names = {r["name"] for r in c.execute("SELECT name FROM categories")}
        assert "Internal Transfer" not in names
        cats = {r["category_id"] for r in c.execute("SELECT category_id FROM transactions")}
        assert cats == {1}
        assert c.execute("SELECT category_id FROM rules WHERE source = 'user'").fetchone()[0] == 1
        from app.analytics import summary

        t = summary(c, "2026-06")["totals"]
        assert (t["saved"], t["withdrawn"], t["savings"]) == (7258.0, 1000.0, 6258.0)


def test_savings_overview_and_tax_withdrawal(client):
    upload(client, "sgkb_account.csv")
    r = client.get("/api/savings").json()
    o = r["overview"]
    assert o["year"] == 2026
    labels = {d["label"] for d in o["destinations"]}
    assert "HäschCash round-ups" in labels
    acct = next(d for d in o["destinations"] if d["renamable"])
    assert client.put("/api/savings/destination", json={"key": acct["key"], "label": "Säule 3a"}).json()["ok"]
    o = client.get("/api/savings").json()["overview"]
    assert "Säule 3a" in {d["label"] for d in o["destinations"]}
    assert client.put("/api/savings/destination", json={"key": "hc:round_up", "label": "x"}).status_code == 400


def test_withdrawal_matched_to_tax_bill(tmp_path, monkeypatch):
    from app import db, savings

    monkeypatch.setenv("FINANCE_DB", str(tmp_path / "t.db"))
    db.init_db()
    with db.session() as c:
        cats = {r["name"]: r["id"] for r in c.execute("SELECT id, name FROM categories")}
        c.execute("INSERT INTO accounts(name, kind) VALUES ('SGKB Account', 'bank')")
        rows = [
            ("a", "2026-02-02", 1500000, "Übertrag von CH9100000000000000000 Max / Ref.-Nr. 1", "own_transfer", "Savings & Pension"),
            ("b", "2026-02-03", -1325000, "Steuern", "payment", "Taxes & Government"),
            ("c", "2026-02-02", -180000, "Steuern", "payment", "Taxes & Government"),
            ("d", "2026-02-26", 100000, "Übertrag von CH9100000000000000000 Max / Ref.-Nr. 2", "own_transfer", "Savings & Pension"),
            ("e", "2026-02-27", -100000, "Übertrag auf CH9100000000000000000 Max / Ref.-Nr. 3", "own_transfer", "Savings & Pension"),
        ]
        for ext, d, cents, raw, typ, cat in rows:
            c.execute(
                """INSERT INTO transactions(account_id, external_id, date, amount_cents, raw_text, merchant, tx_type, category_id, category_source)
                   VALUES (1, ?, ?, ?, ?, ?, ?, ?, 'rule')""",
                (ext, d, cents, raw, raw[:10], typ, cats[cat]),
            )
        o = savings.year_overview(c, 2026)
        assert [w["purpose"] for w in o["withdrawals"]] == ["taxes", "other"]
        assert o["totals"]["took_taxes"] == 15000 and o["totals"]["net"] == -15000
        assert o["totals"]["net_excl_taxes"] == 0
        assert o["destinations"][0]["label"] == "Own account …0000 0"


def test_bulk_category_only_touches_selected(client):
    upload(client, "sgkb_account.csv")
    cats = {c["name"]: c["id"] for c in client.get("/api/categories").json()}
    loan = cats["Credit Card Bill"]  # a default category (transfer kind)
    txs = client.get("/api/transactions", params={"merchant": "Migros"}).json()
    assert len(txs) == 2
    assert client.post("/api/transactions/bulk-category", json={"ids": [txs[0]["id"]], "category_id": loan}).json()["updated"] == 1
    after = {t["id"]: t for t in client.get("/api/transactions", params={"merchant": "Migros"}).json()}
    assert after[txs[0]["id"]]["category"] == "Credit Card Bill" and after[txs[0]["id"]]["category_source"] == "manual"
    assert after[txs[1]["id"]]["category"] == "Groceries"
    # transfer kind: not counted as spending
    # back to rules
    client.post("/api/transactions/bulk-category", json={"ids": [txs[0]["id"]], "category_id": None})
    assert client.get("/api/transactions", params={"merchant": "Migros"}).json()[0]["category_id"] == cats["Groceries"]


def test_yearly_summary(client):
    upload(client, "sgkb_account.csv")
    month = client.get("/api/summary", params={"month": "2026-10"}).json()
    year = client.get("/api/summary", params={"month": "2026"}).json()
    assert year["kind"] == "year" and month["kind"] == "month"
    assert year["totals"]["expenses"] >= month["totals"]["expenses"]
    assert client.get("/api/transactions", params={"month": "2026"}).status_code == 200
    assert client.get("/api/summary", params={"month": "26"}).status_code == 422


def _eating_db(tmp_path, monkeypatch):
    from app import db

    monkeypatch.setenv("FINANCE_DB", str(tmp_path / "e.db"))
    db.init_db()
    c = db.connect()
    cats = {r["name"]: r["id"] for r in c.execute("SELECT id, name FROM categories")}
    c.execute("INSERT INTO accounts(name, kind) VALUES ('SGKB Account', 'bank')")
    rows = [
        ("m1", "2026-02-07", -12000, "Just Eat", "card", cats["Restaurants & Takeaway"]),
        ("m2", "2026-02-10", -1500, "McDonald's", "card", cats["Restaurants & Takeaway"]),
        ("m3", "2026-03-01", -1400, "McDonald's", "card", cats["Restaurants & Takeaway"]),
        ("r1", "2026-02-09", 3000, "TWINT from Anna", "p2p_in", cats["TWINT from People"]),
        ("r2", "2026-02-20", 5000, "TWINT from Ben", "p2p_in", cats["TWINT from People"]),
    ]
    for ext, d, cents, merchant, typ, cat in rows:
        c.execute(
            """INSERT INTO transactions(account_id, external_id, date, amount_cents, raw_text, merchant, tx_type, category_id, category_source)
               VALUES (1, ?, ?, ?, ?, ?, ?, ?, 'rule')""",
            (ext, d, cents, merchant, merchant, typ, cat),
        )
    c.commit()
    ids = {r["external_id"]: r["id"] for r in c.execute("SELECT id, external_id FROM transactions")}
    c.close()
    return ids


def test_eating_overview_and_repayments(tmp_path, monkeypatch):
    ids = _eating_db(tmp_path, monkeypatch)
    from app.main import app

    with TestClient(app) as client:
        o = client.get("/api/eating").json()
        meals = {m["id"]: m for m in o["meals"]}
        assert len(meals) == 3
        big = meals[ids["m1"]]
        # Anna paid back within 2 days -> candidate and "friends" suggestion; Ben (13 days later) is not
        assert [c["id"] for c in big["candidates"]] == [ids["r1"]]
        assert big["suggested"] == "friends" and meals[ids["m2"]]["suggested"] == "alone"

        client.post("/api/eating/repayments", json={"meal_id": ids["m1"], "repayment_id": ids["r1"]})
        o = client.get("/api/eating").json()
        big = next(m for m in o["meals"] if m["id"] == ids["m1"])
        assert big["net"] == 90.0 and big["company"] == "friends"
        # the repayment now lowers eating-out spending instead of counting as income
        feb = client.get("/api/summary", params={"month": "2026-02"}).json()
        rest = next(c for c in feb["categories"] if c["category"] == "Restaurants & Takeaway")
        assert rest["amount"] == 105.0 and feb["totals"]["income"] == 50.0

        client.delete(f"/api/eating/repayments/{ids['r1']}")
        feb = client.get("/api/summary", params={"month": "2026-02"}).json()
        assert feb["totals"]["income"] == 80.0

        client.put("/api/eating/company", json={"ids": [ids["m2"], ids["m3"]], "company": "alone"})
        client.put("/api/eating/alone-limit", json={"value": 200})
        o = client.get("/api/eating").json()
        assert o["totals"]["alone"]["n"] == 2 and o["alone_limit"] == 200


def test_recurring_services_groups_and_irregular(tmp_path, monkeypatch):
    from app import db
    from app.recurring import services_overview

    monkeypatch.setenv("FINANCE_DB", str(tmp_path / "s.db"))
    db.init_db()
    c = db.connect()
    digital = c.execute("SELECT id FROM categories WHERE name = 'Subscriptions & Digital'").fetchone()["id"]
    c.execute("INSERT INTO accounts(name, kind) VALUES ('SGKB Visa', 'card')")
    rows = []
    for m in range(1, 11):
        rows.append((f"pa{m}", f"2026-{m:02d}-01", -1000, "Patreon"))  # tier 1
        rows.append((f"pb{m}", f"2026-{m:02d}-14", -500, "Patreon"))  # tier 2
    # Twitch: irregular amounts and days, several per month
    for i, (d, cents) in enumerate([("01-03", 710), ("01-20", 500), ("02-11", 710), ("03-02", 1200),
                                     ("03-25", 710), ("05-09", 710), ("06-30", 300), ("08-17", 710)]):
        rows.append((f"tw{i}", f"2026-{d}", -cents, "Twitch"))
    # same service under a second spelling
    for i, d in enumerate(["02-05", "04-19", "06-02", "07-23", "09-11", "10-28"]):
        rows.append((f"ss{i}", f"2026-{d}", -260 - i * 37, "SubscribeStar" if i % 2 else "Subscribestar"))
    for ext, d, cents, merchant in rows:
        c.execute(
            """INSERT INTO transactions(account_id, external_id, date, amount_cents, raw_text, merchant, tx_type, category_id, category_source)
               VALUES (1, ?, ?, ?, ?, ?, 'card', ?, 'rule')""",
            (ext, d, cents, merchant, merchant, digital),
        )
    c.commit()
    o = services_overview(c)
    c.close()

    assert o["services"]["patreon"] == {"total": 150.0, "n": 20}
    irregular = {x["key"]: x for x in o["irregular"]}
    assert set(irregular) == {"twitch", "subscribestar"}  # Patreon has a fixed rhythm
    assert irregular["twitch"]["total"] == 55.5 and irregular["twitch"]["n"] == 8
    assert irregular["subscribestar"]["merchants"] == ["SubscribeStar", "Subscribestar"]
    assert o["digital"]["total"] == round(150 + 55.5 + sum(2.6 + i * 0.37 for i in range(6)), 2)


def test_spending_patterns(tmp_path, monkeypatch):
    from app import db, patterns

    monkeypatch.setenv("FINANCE_DB", str(tmp_path / "p.db"))
    db.init_db()
    c = db.connect()
    cats = {r["name"]: r["id"] for r in c.execute("SELECT id, name FROM categories")}
    c.execute("INSERT INTO accounts(name, kind) VALUES ('SGKB Account', 'bank')")
    rows = [
        ("2026-01-26", 580000, "Employer AG", "Salary"),  # payday (a Monday)
        ("2026-01-27", -5000, "Coop", "Groceries"),  # day 2 after payday, Tuesday
        ("2026-01-31", -1500, "avec", "Groceries"),  # Saturday, small
        ("2026-02-10", -3000, "Coop", "Groceries"),  # day 16, Tuesday
        ("2026-02-20", -165000, "Landlord AG", "Housing & Utilities"),  # fixed cost: ignored
        ("2026-02-21", -50000, "Garage", "Car & Parking"),  # one-off
        ("2026-02-22", -1000, "Bakery", "Restaurants & Takeaway"),  # last day of data, Sunday
    ]
    for i, (d, cents, merchant, cat) in enumerate(rows):
        c.execute(
            """INSERT INTO transactions(account_id, external_id, date, amount_cents, raw_text, merchant, tx_type, category_id, category_source)
               VALUES (1, ?, ?, ?, ?, ?, 'card', ?, 'rule')""",
            (f"p{i}", d, cents, merchant, merchant, cats[cat]),
        )
    c.commit()
    o = patterns.overview(c, 2026)
    assert o["period"]["start"] == "2026-01-26" and o["period"]["end"] == "2026-02-22"
    assert o["totals"]["everyday"] == 105.0 and o["totals"]["total"] == 605.0
    assert [i["merchant"] for i in o["one_offs"]["items"]] == ["Garage"]
    tue = o["weekdays"][1]
    assert tue["total"] == 80.0 and tue["days"] == 4
    first, second, third, last = o["cycle"]["buckets"]
    assert first["total"] == 65.0 and first["days"] == 7
    assert third["total"] == 30.0
    assert o["small"]["n"] == 2 and o["small"]["total"] == 25.0
    assert o["top_days"][0]["date"] == "2026-02-21"
    c.close()


def test_youtube_premium_is_its_own_merchant(tmp_path, monkeypatch):
    import sqlite3

    from app import db
    from app.parsers import parse

    # import: the booking text decides, not the merchant field
    csv_text = (
        "TransactionId,CardId,Date,ValutaDate,Amount,Currency,OriginalAmount,OriginalCurrency,MerchantName,MerchantPlace,MerchantCountry,StateType,Details,Type,Exchange Rate\n"
        "a1,400000XXXXXX0001,2026-10-21 10:00:00,2026-10-22 00:00:00,17.900,CHF,,,YouTube,,,BOOKED,GOOGLE *YouTubePremium,merchant,\n"
        "a2,400000XXXXXX0001,2026-10-02 10:00:00,2026-10-03 00:00:00,3.950,CHF,,,YouTube,,,BOOKED,GOOGLE *YouTube,merchant,\n"
    )
    txs = parse(csv_text.encode()).transactions
    assert [t.merchant for t in txs] == ["YouTube Premium", "YouTube"]

    # migration: an older database gets the name, and the "known" decision moves along
    path = tmp_path / "old.db"
    monkeypatch.setenv("FINANCE_DB", str(path))
    db.init_db()
    c = db.connect()
    c.execute("INSERT INTO accounts(name, kind) VALUES ('SGKB Visa', 'card')")
    for i, m in enumerate(range(5, 11)):
        c.execute(
            "INSERT INTO transactions(account_id, external_id, date, amount_cents, raw_text, merchant, tx_type) VALUES (1, ?, ?, -1790, 'GOOGLE *YouTubePremium', 'YouTube', 'card')",
            (f"p{i}", f"2026-{m:02d}-21"),
        )
        c.execute(
            "INSERT INTO transactions(account_id, external_id, date, amount_cents, raw_text, merchant, tx_type) VALUES (1, ?, ?, -395, 'GOOGLE *YouTube', 'YouTube', 'card')",
            (f"y{i}", f"2026-{m:02d}-02"),
        )
    c.execute("INSERT INTO recurring_marks(merchant, frequency, amount, status, marked_at) VALUES ('YouTube', 'monthly', 17.9, 'known', '2026-11-18')")
    c.execute("INSERT INTO recurring_marks(merchant, frequency, amount, status, marked_at) VALUES ('YouTube', 'monthly', 3.95, 'known', '2026-11-18')")
    c.execute("PRAGMA user_version = 4")
    c.commit()
    c.close()
    db.init_db()
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    names = {r["merchant"]: r["n"] for r in c.execute("SELECT merchant, COUNT(*) AS n FROM transactions GROUP BY merchant")}
    assert names == {"YouTube Premium": 6, "YouTube": 6}
    marks = sorted((r["merchant"], r["amount"]) for r in c.execute("SELECT merchant, amount FROM recurring_marks"))
    assert marks == [("YouTube", 3.95), ("YouTube Premium", 17.9)]
    c.close()


def test_bimonthly_short_and_yearly_price_change():
    ref = date(2026, 11, 2)
    d = date.fromisoformat
    pays = {
        # health insurance every two months, with a yearly price step
        "Helsana": [Payment(i, d(x), a, "Health & Insurance") for i, (x, a) in enumerate(
            [("2025-10-31", 610.0), ("2025-12-31", 642.0), ("2026-03-02", 642.0), ("2026-04-30", 642.0),
             ("2026-06-30", 642.0), ("2026-08-31", 642.0), ("2026-11-02", 642.0)])],
        # tried for two months
        "StreamBox": [Payment(20, d("2024-10-10"), 14.90, "Subscriptions & Digital"),
                      Payment(21, d("2024-11-10"), 14.90, "Subscriptions & Digital")],
        # yearly policy, +25%
        "AXA": [Payment(30, d("2025-07-01"), 160.00, "Health & Insurance"),
                Payment(31, d("2026-07-01"), 200.00, "Health & Insurance")],
        # two lunches a month apart at the same price: a shop, not a subscription
        "Bistro": [Payment(40, d("2026-01-10"), 18.0, "Restaurants & Takeaway"),
                   Payment(41, d("2026-02-10"), 18.0, "Restaurants & Takeaway")],
    }
    found = {r.merchant: r for r in detect(pays, ref)}
    assert found["Helsana"].frequency == "bi-monthly" and found["Helsana"].active
    assert round(found["Helsana"].monthly_cost) == 321
    assert found["StreamBox"].tags[:2] == ["short", "stopped"] and not found["StreamBox"].active
    assert found["AXA"].frequency == "yearly" and found["AXA"].amount == 200.0
    assert found["AXA"].price_change_pct == 25.0
    assert "Bistro" not in found


def test_merchant_spellings_are_one_subscription(client):
    from app import db

    c = db.connect()
    c.execute("INSERT INTO accounts(name, kind) VALUES ('SGKB Account', 'bank')")
    for i, (d, m) in enumerate([("2025-07-05", "Salt Mobile Sa"), ("2025-08-05", "Salt Mobile Sa"), ("2025-09-05", "Salt Mobile Sa"),
                                ("2025-10-05", "Salt Mobile SA"), ("2025-11-05", "Salt Mobile SA"), ("2025-12-05", "Salt Mobile SA")]):
        c.execute(
            "INSERT INTO transactions(account_id, external_id, date, amount_cents, raw_text, merchant, tx_type) VALUES (1, ?, ?, -9450, ?, ?, 'payment')",
            (f"s{i}", d, m, m),
        )
    c.commit()
    c.close()
    items = [r for r in client.get("/api/recurring").json() if r["merchant"].lower().startswith("salt mobile")]
    assert len(items) == 1 and items[0]["merchant"] == "Salt Mobile SA" and items[0]["occurrences"] == 6


# ---------------------------------------------------------------- weeks and month comparison

def _spending_db(tmp_path, monkeypatch, rows):
    from app import db

    monkeypatch.setenv("FINANCE_DB", str(tmp_path / "cmp.db"))
    db.init_db()
    c = db.connect()
    cats = {r["name"]: r["id"] for r in c.execute("SELECT id, name FROM categories")}
    c.execute("INSERT INTO accounts(name, kind) VALUES ('SGKB Account', 'bank')")
    for i, (d, cents, merchant, cat) in enumerate(rows):
        c.execute(
            """INSERT INTO transactions(account_id, external_id, date, amount_cents, raw_text, merchant, tx_type, category_id, category_source)
               VALUES (1, ?, ?, ?, ?, ?, 'card', ?, 'rule')""",
            (f"x{i}", d, cents, merchant, merchant, cats[cat]),
        )
    c.commit()
    return c


def test_week_periods(tmp_path, monkeypatch):
    from app import analytics

    rows = [
        ("2026-11-16", -4000, "Coop", "Groceries"),  # Monday: first day of W47
        ("2026-11-22", -1000, "avec", "Groceries"),  # Sunday: last day of W47
        ("2026-11-23", -2500, "Coop", "Groceries"),  # Monday: first day of W48
        ("2026-11-15", -700, "Coop", "Groceries"),  # Sunday before: still W46
        ("2025-12-29", -1000, "Coop", "Groceries"),  # a Monday that belongs to 2026-W01
    ]
    c = _spending_db(tmp_path, monkeypatch, rows)
    assert analytics.period_bounds("2026-W47") == ("2026-11-16", "2026-11-23")
    assert analytics.week_of(date(2026, 11, 25)) == "2026-W48"
    assert analytics.shift_period("2026-W01", -1) == "2025-W52"
    assert [w["week"] for w in analytics.weeks(c)] == ["2026-W48", "2026-W47", "2026-W46", "2026-W01"]
    assert analytics.weeks(c)[1] == {"week": "2026-W47", "start": "2026-11-16", "end": "2026-11-22"}
    s = analytics.summary(c, "2026-W47")
    assert s["kind"] == "week" and s["totals"]["expenses"] == 50.0 and s["previous_totals"]["expenses"] == 7.0
    nxt = analytics.summary(c, "2026-W48")
    assert nxt["previous_totals"]["expenses"] == 50.0 and nxt["in_progress_until"] == "2026-11-23"
    trend = analytics.week_trend(c, 3, until="2026-W48")
    assert [(p["week"], p["expenses"]) for p in trend] == [("2026-W46", 7.0), ("2026-W47", 50.0), ("2026-W48", 25.0)]
    c.close()

    from app.main import app

    with TestClient(app) as client:
        assert client.get("/api/summary", params={"month": "2026-W47"}).json()["totals"]["expenses"] == 50.0
        assert client.get("/api/summary", params={"month": "2026-W60"}).status_code == 422
        txs = client.get("/api/transactions", params={"month": "2026-W47"}).json()
        assert sorted(t["date"] for t in txs) == ["2026-11-16", "2026-11-22"]


def test_compare_months(tmp_path, monkeypatch):
    from app import compare

    rows = []
    # October starts on the 5th (partial), then 12 complete months: groceries 100 on the 5th and 100 on the 25th, rent 1000 on the 28th
    for m in ["2025-10", "2025-11", "2025-12"] + [f"2026-{i:02d}" for i in range(1, 11)]:
        rows += [(f"{m}-05", -10000, "Coop", "Groceries"), (f"{m}-25", -10000, "Coop", "Groceries"),
                 (f"{m}-28", -100000, "Landlord", "Housing & Utilities")]
    rows.append(("2026-02-10", -1500000, "Gemeinde", "Taxes & Government"))  # yearly tax: an outlier
    # November so far (data up to the 20th): groceries 300, and the bimonthly insurance came early
    rows += [("2026-11-03", -30000, "Coop", "Groceries"), ("2026-11-02", -90000, "Insurer", "Health & Insurance"),
             ("2026-11-20", -1000, "avec", "Groceries")]
    # the insurance is usually paid at the end of every second month
    rows += [(f"2026-{i:02d}-30", -90000, "Insurer", "Health & Insurance") for i in (4, 6, 8, 10)]
    c = _spending_db(tmp_path, monkeypatch, rows)

    o = compare.compare(c, "2026-11")
    assert o["in_progress"] and o["cutoff_day"] == 20
    assert o["typical_months"][0] == "2025-11" and o["typical_months"][-1] == "2026-10"
    t = o["total"]
    assert t["part"] == 1210.0
    # typical first 20 days = 100 (the tax month doesn't move the median)
    assert t["typical_part"] == 100.0 and t["rank"]["pos"] == 2
    groc = next(x for x in o["categories"] if x["category"] == "Groceries")
    assert groc["part"] == 310.0 and groc["typical_part"] == 100.0 and groc["rank"] == {"pos": 1, "of": 13}
    assert groc["estimate"] == 410.0  # + the 100 that usually comes after the 20th
    health = next(x for x in o["categories"] if x["category"] == "Health & Insurance")
    assert health["estimate"] == 900.0  # the early premium isn't expected a second time
    rent = next(x for x in o["categories"] if x["category"] == "Housing & Utilities")
    assert rent["part"] == 0 and rent["estimate"] == 1000.0
    assert t["estimate"] == 900.0 + 410.0 + 1000.0
    assert t["previous"]["month"] == "2026-10" and t["last_year"]["month"] == "2025-11"
    assert [p["merchant"] for p in o["big_payments"]] == ["Insurer", "Coop"]

    # a complete month is compared as a whole
    oct_ = compare.compare(c, "2026-10")
    assert not oct_["in_progress"] and oct_["total"]["part"] == oct_["total"]["full"] == 2100.0
    assert "estimate" not in oct_["total"]
    c.close()
