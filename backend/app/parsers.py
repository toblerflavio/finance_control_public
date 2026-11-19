"""Importers for the two export formats:

* SGKB e-banking account statement CSV ("Kontoauszug_*.csv")
    Datum;Valuta;Buchungstext;Belastung;Gutschrift;Saldo;
* Viseca (SGKB Visa) transactions CSV ("Transactions_*.csv")
    TransactionId,CardId,Date,ValutaDate,Amount,Currency,OriginalAmount,...
"""

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import datetime

from .normalize import clean_merchant

SGKB_ACCOUNT = "sgkb_account"
VISECA_CARD = "viseca_card"

ACCOUNT_FOR_FORMAT = {
    SGKB_ACCOUNT: ("SGKB Account", "bank"),
    VISECA_CARD: ("SGKB Visa", "card"),
}


class ImportFormatError(ValueError):
    pass


@dataclass
class ParsedTx:
    external_id: str
    date: str  # ISO yyyy-mm-dd
    booking_date: str | None
    amount_cents: int  # signed: negative = outflow
    currency: str
    orig_amount_cents: int | None
    orig_currency: str | None
    raw_text: str
    merchant: str
    tx_type: str


@dataclass
class ParseResult:
    format: str
    transactions: list[ParsedTx]
    skipped: int = 0  # rows intentionally not imported (e.g. pending card bookings)


def decode(content: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return content.decode(enc)
        except UnicodeDecodeError:
            continue
    return content.decode("latin-1")


def detect_format(text: str) -> str:
    header = text.lstrip("﻿").splitlines()[0] if text.strip() else ""
    if header.startswith("Datum;Valuta;Buchungstext;"):
        return SGKB_ACCOUNT
    if header.startswith("TransactionId,CardId,"):
        return VISECA_CARD
    raise ImportFormatError(
        "Unknown file format. Expected an SGKB account CSV (Datum;Valuta;Buchungstext;...) "
        "or a Viseca card CSV (TransactionId,CardId,...)."
    )


def parse(content: bytes) -> ParseResult:
    text = decode(content)
    fmt = detect_format(text)
    if fmt == SGKB_ACCOUNT:
        return ParseResult(fmt, parse_sgkb_account(text))
    txs, skipped = parse_viseca(text)
    return ParseResult(fmt, txs, skipped)


# ---------------------------------------------------------------- helpers

def parse_chf(value: str) -> int | None:
    """"4'228.27" -> 422827 cents. Empty -> None."""
    v = (value or "").strip().replace("'", "").replace("’", "").replace(" ", "")
    if not v:
        return None
    negative = v.startswith("-")
    v = v.lstrip("+-")
    if "." in v:
        whole, frac = v.split(".", 1)
    else:
        whole, frac = v, "0"
    frac = (frac + "00")[:3]  # keep 3 digits to round correctly
    cents = int(whole or "0") * 100 + round(int(frac) / 10)
    return -cents if negative else cents


def swiss_date(value: str) -> str:
    return datetime.strptime(value.strip(), "%d.%m.%Y").date().isoformat()


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


# ---------------------------------------------------------------- SGKB account

_REF = r"(?: / Ref\.-Nr\. (?P<ref>\d+))?"
_SGKB_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"^#?HäschCash (?P<rest>.*?)" + _REF + r"$", re.I), "savings"),
    (re.compile(r"^Übertrag (?P<dir>auf|von) (?P<iban>[A-Z]{2}[\d ]+?) (?P<name>.+?)" + _REF + r"$", re.I), "own_transfer"),
    (re.compile(r"^Kartenbezug (?P<party>.+)$", re.I), "card"),
    (re.compile(r"^Bancomat-Bezug (?P<party>.+)$", re.I), "cash"),
    (re.compile(r"^TWINT-Zahlung (?P<party>.+)$", re.I), "twint"),
    (re.compile(r"^TWINT-Belastung (?P<party>.+)$", re.I), "p2p_out"),
    (re.compile(r"^TWINT-Gutschrift (?P<party>.+)$", re.I), "p2p_in"),
    (re.compile(r"^Belastung: Lastschriftverfahren / Ref\.-Nr\. (?P<ref>\d+) (?P<party>.+)$", re.I), "direct_debit"),
    (re.compile(r"^Zahlungseingang / Ref\.-Nr\. (?P<ref>\d+) (?P<party>.+)$", re.I), "incoming"),
    (re.compile(r"^(?P<kind>[^/]+?) / Ref\.-Nr\. (?P<ref>\d+) (?P<party>.+)$", re.I), "payment"),
]


def haeschcash_kind(text: str) -> str:
    """round_up (Münz: card payments rounded up to 10 CHF), sweep (Saldomanager: balance above a limit),
    special (Spezialsparevent) or other."""
    t = text.lower()
    if "münz" in t:
        return "round_up"
    if "saldomanager" in t:
        return "sweep"
    if "spezialsparevent" in t:
        return "special"
    return "other"


HAESCHCASH_MERCHANT = {
    "round_up": "HäschCash round-up",
    "sweep": "HäschCash Saldomanager",
    "special": "HäschCash special event",
    "other": "HäschCash",
}


def haeschcash_merchant(text: str) -> str:
    return HAESCHCASH_MERCHANT[haeschcash_kind(text)]


def haeschcash_goal(text: str) -> str | None:
    m = re.search(r"für Sparziel (.+?)(?: / Ref\.|$)", text, re.I)
    return m[1].strip() if m else None


def own_account_iban(text: str) -> str | None:
    """IBAN of the own account in an 'Übertrag auf/von <IBAN> <Name>' booking (spaces removed)."""
    m = re.search(r"Übertrag (?:auf|von) ([A-Z]{2}[\d ]+)", text, re.I)
    return m[1].replace(" ", "") if m else None


def describe_sgkb_text(text: str) -> tuple[str, str]:
    """Returns (merchant, tx_type) for an SGKB booking text."""
    for pattern, tx_type in _SGKB_PATTERNS:
        m = pattern.match(text)
        if not m:
            continue
        if tx_type == "savings":
            return haeschcash_merchant(text), tx_type
        if tx_type == "own_transfer":
            return ("Transfer to own account" if m["dir"].lower() == "auf" else "Transfer from own account"), tx_type
        if tx_type == "cash":
            return "Cash withdrawal", tx_type
        party = m["party"]
        if tx_type == "p2p_out":
            return f"TWINT to {party}", tx_type
        if tx_type == "p2p_in":
            return f"TWINT from {party}", tx_type
        return clean_merchant(party), tx_type
    return clean_merchant(text), "other"


def parse_sgkb_account(text: str) -> list[ParsedTx]:
    reader = csv.reader(io.StringIO(text.lstrip("﻿")), delimiter=";")
    header = next(reader)
    cols = {name.strip(): i for i, name in enumerate(header) if name.strip()}
    required = ["Datum", "Valuta", "Buchungstext", "Belastung", "Gutschrift"]
    if any(c not in cols for c in required):
        raise ImportFormatError(f"SGKB CSV is missing columns, found: {list(cols)}")

    out: list[ParsedTx] = []
    for row in reader:
        if not row or not row[cols["Datum"]].strip():
            continue
        get = lambda c: row[cols[c]] if cols.get(c) is not None and cols[c] < len(row) else ""  # noqa: E731
        raw = _squash(get("Buchungstext"))
        debit = parse_chf(get("Belastung"))
        credit = parse_chf(get("Gutschrift"))
        amount = (credit or 0) - (debit or 0)
        valuta = get("Valuta").strip()
        booking = swiss_date(get("Datum"))
        merchant, tx_type = describe_sgkb_text(raw)
        # No transaction id in the export: hash the whole row. The running balance
        # (Saldo) makes two identical purchases on the same day distinct, while the
        # same row in an overlapping re-export hashes identically -> deduplicated.
        fingerprint = "|".join(c.strip() for c in row)
        ext_id = hashlib.sha1(fingerprint.encode()).hexdigest()
        out.append(
            ParsedTx(
                external_id=ext_id,
                date=swiss_date(valuta) if valuta else booking,
                booking_date=booking,
                amount_cents=amount,
                currency="CHF",
                orig_amount_cents=None,
                orig_currency=None,
                raw_text=raw,
                merchant=merchant,
                tx_type=tx_type,
            )
        )
    return out


# ---------------------------------------------------------------- Viseca card

# the card export's merchant field says "YouTube" for everything Google bills; the booking
# text tells the product apart ("GOOGLE *YouTubePremium" vs "GOOGLE *YouTube")
PRODUCTS_IN_DETAILS = [(re.compile(r"youtube ?premium", re.I), "YouTube Premium")]


def product_from_details(details: str) -> str | None:
    return next((name for pattern, name in PRODUCTS_IN_DETAILS if pattern.search(details or "")), None)


def parse_viseca(text: str) -> tuple[list[ParsedTx], int]:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    out: list[ParsedTx] = []
    skipped = 0
    for row in reader:
        if not (row.get("TransactionId") or "").strip():
            continue
        if (row.get("StateType") or "BOOKED").strip().upper() != "BOOKED":
            skipped += 1  # pending rows can still change; import them once booked
            continue
        charge = parse_chf(row["Amount"]) or 0
        orig = parse_chf(row.get("OriginalAmount", ""))
        details = _squash(row.get("Details", ""))
        name = _squash(row.get("MerchantName", ""))
        place = _squash(row.get("MerchantPlace", ""))
        if charge < 0 and not name:
            merchant, tx_type = "Card payment received", "card_payment"
        else:
            merchant, tx_type = product_from_details(details) or clean_merchant(name or details), "card"
        raw = " · ".join(p for p in (details, place, (row.get("MerchantCountry") or "").strip()) if p)
        out.append(
            ParsedTx(
                external_id=row["TransactionId"].strip(),
                date=row["Date"].strip()[:10],
                booking_date=(row.get("ValutaDate") or "").strip()[:10] or None,
                # Viseca: positive Amount = you were charged -> outflow
                amount_cents=-charge,
                currency=(row.get("Currency") or "CHF").strip(),
                orig_amount_cents=-orig if orig is not None else None,
                orig_currency=(row.get("OriginalCurrency") or "").strip() or None,
                raw_text=raw or details,
                merchant=merchant,
                tx_type=tx_type,
            )
        )
    return out, skipped
