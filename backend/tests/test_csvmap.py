"""Other banks' and cards' CSV files: set up the columns once, then they import like the built-in ones.
All data here is made up."""

import json

import pytest
from fastapi.testclient import TestClient

from app.csvmap import parse_amount, parse_date

BANK_CSV = """Datum von:;="2026-10-01"
Datum bis:;="2026-10-31"
Konto:;="CH0000000000000000000"

Datum;Avisierungstext;Gutschrift in CHF;Lastschrift in CHF;Label
31.10.2026;"KAUF/DIENSTLEISTUNG VOM 30.10.2026 KARTEN NR. XXXX1234 MIGROS BERN";;-45.20;
30.10.2026;"TWINT GELD EMPFANGEN VON MAX MUSTER";20.00;;
28.10.2026;"GIRO POST MUSTER SOFTWARE AG LOHN OKTOBER";5'800.00;;
28.10.2026;"KAUF/DIENSTLEISTUNG VOM 27.10.2026 COOP-1234 BERN";;-12.35;
28.10.2026;"KAUF/DIENSTLEISTUNG VOM 27.10.2026 COOP-1234 BERN";;-12.35;

Disclaimer:
This is not an official document.
""".encode("cp1252")

CARD_CSV = b"""Transaction date,Description,Amount,Currency
2026-10-03,NETFLIX.COM,15.90,CHF
2026-10-05,SBB CFF FFS,"1,234.50",CHF
2026-10-07,PAYMENT RECEIVED - THANK YOU,-250.00,CHF
"""


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FINANCE_DB", str(tmp_path / "test.db"))
    from app.main import app

    with TestClient(app) as c:
        yield c


def post(client, name, content):
    return client.post("/api/import", files=[("files", (name, content, "text/csv"))]).json()[0]


def save(client, name, content, fmt_name, mapping):
    return client.post(
        "/api/import/formats",
        files={"file": (name, content, "text/csv")},
        data={"name": fmt_name, "mapping": json.dumps(mapping)},
    )


def test_values():
    assert parse_amount("5'800.00", ".") == 580000
    assert parse_amount("-1.234,50", ",") == -123450
    assert parse_amount("(12.00)", ".") == -1200
    assert parse_amount("12.50 CHF", ".") == 1250
    assert parse_amount("", ".") is None
    assert parse_date("2026-10-01 13:24:48", "%Y-%m-%d") == "2026-10-01"
    assert parse_date("Total", "%d.%m.%Y") is None


def test_unknown_bank_csv_is_set_up_once(client):
    r = post(client, "konto.csv", BANK_CSV)
    assert r["ok"] is False and r["needs_mapping"]
    p = r["preview"]
    # the account info lines above the header are skipped
    assert p["delimiter"] == ";" and p["header_row"] == 4 and p["headers"][1] == "Avisierungstext"
    g = p["guess"]
    assert (g["date_col"], g["date_format"], g["amount_mode"], g["debit_col"], g["credit_col"], g["text_cols"]) == (
        0, "%d.%m.%Y", "split", 3, 2, [1]
    )

    mapping = {**g, "delimiter": p["delimiter"], "header_row": p["header_row"], "account_name": "Other bank", "account_kind": "bank"}
    # dry run: how the transactions will look
    pv = client.post(
        "/api/import/preview",
        files={"file": ("konto.csv", BANK_CSV, "text/csv")},
        data={"mapping": json.dumps(mapping)},
    ).json()
    assert pv["parsed"] == 5 and pv["skipped"] == 2  # the disclaimer lines
    assert [s["merchant"] for s in pv["sample"]][:2] == ["Migros", "TWINT from Max Muster"]
    assert pv["sample"][0]["amount"] == -45.20 and pv["sample"][2]["amount"] == 5800.0

    res = save(client, "konto.csv", BANK_CSV, "Other bank CSV", mapping).json()
    assert res["ok"] and res["account"] == "Other bank" and res["new"] == 5  # both Coop purchases stay
    assert res["format"] == "csv:Other bank CSV"

    # next time it's recognised by its header, and nothing is imported twice
    again = post(client, "konto_november.csv", BANK_CSV)
    assert again["ok"] and again["new"] == 0 and again["duplicates"] == 5

    txs = {t["merchant"]: t for t in client.get("/api/transactions").json()}
    assert txs["Migros"]["category"] == "Groceries"
    assert txs["TWINT from Max Muster"]["tx_type"] == "p2p_in"
    assert txs["Muster Software Ag Lohn Oktober"]["category"] == "Salary"  # "Lohn" in the text
    formats = client.get("/api/import/formats").json()
    assert [f["name"] for f in formats] == ["Other bank CSV"]


def test_card_csv_with_positive_purchases(client):
    p = post(client, "card.csv", CARD_CSV)["preview"]
    g = p["guess"]
    assert g["out_sign"] == "positive" and g["amount_col"] == 2 and g["currency_col"] == 3
    mapping = {**g, "delimiter": ",", "header_row": 0, "account_name": "Credit card", "account_kind": "card"}
    res = save(client, "card.csv", CARD_CSV, "My card", mapping).json()
    assert res["new"] == 3
    txs = {t["merchant"]: t for t in client.get("/api/transactions").json()}
    assert txs["SBB"]["amount"] == -1234.50 and txs["SBB"]["category"] == "Public Transport"
    paid = txs["Payment Received Thank You"]
    assert paid["amount"] == 250.0 and paid["category"] == "Credit Card Bill"
    status = {a["name"]: a for a in client.get("/api/data-status").json()}
    assert status["Credit card"]["kind"] == "card"


def test_bad_mapping_is_explained(client):
    r = save(client, "card.csv", CARD_CSV, "x", {"delimiter": ",", "header_row": 0, "account_name": "A", "account_kind": "card"})
    assert r.status_code == 400 and "date column" in r.json()["detail"]


def test_deleting_a_format(client):
    p = post(client, "card.csv", CARD_CSV)["preview"]
    mapping = {**p["guess"], "delimiter": ",", "header_row": 0, "account_name": "Credit card", "account_kind": "card"}
    save(client, "card.csv", CARD_CSV, "My card", mapping)
    (f,) = client.get("/api/import/formats").json()
    client.delete(f"/api/import/formats/{f['id']}")
    assert post(client, "card.csv", CARD_CSV)["needs_mapping"]


def test_delete_all_data(client):
    p = post(client, "card.csv", CARD_CSV)["preview"]
    mapping = {**p["guess"], "delimiter": ",", "header_row": 0, "account_name": "Credit card", "account_kind": "card"}
    save(client, "card.csv", CARD_CSV, "My card", mapping)
    client.post("/api/categories", json={"name": "Pets", "kind": "expense"})
    assert client.post("/api/reset", json={"confirm": "nope"}).status_code == 422

    # data only: setup stays
    assert client.post("/api/reset", json={"confirm": "delete"}).json()["ok"]
    assert client.get("/api/transactions").json() == [] and client.get("/api/imports").json() == []
    assert client.get("/api/data-status").json() == []
    assert len(client.get("/api/import/formats").json()) == 1
    assert "Pets" in {c["name"] for c in client.get("/api/categories").json()}
    assert post(client, "card.csv", CARD_CSV)["new"] == 3  # imports again as new

    # everything: back to a fresh install
    client.post("/api/reset", json={"confirm": "delete", "everything": True})
    assert client.get("/api/transactions").json() == [] and client.get("/api/import/formats").json() == []
    names = {c["name"] for c in client.get("/api/categories").json()}
    assert "Pets" not in names and "Groceries" in names
    assert any(r["source"] == "default" for r in client.get("/api/rules").json())
