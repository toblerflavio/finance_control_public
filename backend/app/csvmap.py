"""Any other bank or card CSV: you tell the app once which column is what (a "format"),
it's saved and recognised by the file's header row from then on.

A format (stored as JSON in csv_profiles.config):
  delimiter       ";" "," "\t" or "|"
  header_row      index of the header line (some exports start with a few lines of account info)
  date_col        column index of the date
  date_format     strptime format, e.g. "%d.%m.%Y"
  amount_mode     "signed": one amount column | "split": separate debit (out) and credit (in) columns
  amount_col      for "signed"
  debit_col, credit_col   for "split"
  out_sign        "negative": negative = money out (most banks) | "positive": positive = money out (most cards)
  decimal         "." or ","
  text_cols       columns joined into the booking text
  currency_col    optional
  id_col          optional transaction id, the safest way to skip duplicates
  account_name, account_kind ("bank" / "card")
"""

import csv
import hashlib
import io
import json
import re
import sqlite3
from collections import Counter
from datetime import datetime

from .fx import normalize as normalize_currency
from .normalize import clean_merchant

DELIMITERS = [";", ",", "\t", "|"]
DATE_FORMATS = ["%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%Y/%m/%d", "%Y%m%d"]
PREVIEW_ROWS = 8
MAX_HEADER_SEARCH = 30


class MappingError(ValueError):
    pass


# ---------------------------------------------------------------- reading the file

def split_rows(text: str, delimiter: str) -> list[list[str]]:
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿")), delimiter=delimiter))
    return [[c.strip() for c in r] for r in rows]


def guess_delimiter(text: str) -> str:
    lines = [l for l in text.lstrip("﻿").splitlines()[:MAX_HEADER_SEARCH] if l.strip()]
    best, best_score = ";", -1
    for d in DELIMITERS:
        counts = [len(r) for r in csv.reader(lines, delimiter=d)]
        if not counts:
            continue
        common, n = Counter(counts).most_common(1)[0]
        score = n * (common - 1)  # many lines with the same, larger number of columns
        if common > 1 and score > best_score:
            best, best_score = d, score
    return best


def _looks_like_data(cell: str) -> bool:
    return bool(re.fullmatch(r"[-+]?[\d'’ .,/:-]+", cell)) and any(ch.isdigit() for ch in cell)


def guess_header_row(rows: list[list[str]]) -> int:
    """The header is the first line that has as many columns as the data below it and
    consists of labels rather than numbers and dates."""
    width = Counter(len(r) for r in rows[: MAX_HEADER_SEARCH * 3] if len(r) > 1).most_common(1)
    if not width:
        return 0
    w = width[0][0]
    for i, r in enumerate(rows[:MAX_HEADER_SEARCH]):
        filled = [c for c in r if c]
        if len(r) == w and len(filled) >= 2 and not any(_looks_like_data(c) for c in filled):
            return i
    return 0


def signature(header: list[str]) -> str:
    return "|".join(re.sub(r"\s+", " ", c).strip().lower() for c in header)


# ---------------------------------------------------------------- values

def parse_amount(value: str, decimal: str) -> int | None:
    """"-1'234.50" / "1.234,50" / "(12.00)" / "12.50 CHF" -> signed cents. Empty -> None."""
    v = (value or "").strip()
    if not v:
        return None
    negative = v.startswith("-") or (v.startswith("(") and v.endswith(")")) or v.endswith("-")
    v = re.sub(r"[^\d.,]", "", v)
    if not v or not any(ch.isdigit() for ch in v):
        return None
    if decimal == ",":
        v = v.replace(".", "").replace(",", ".")
    else:
        v = v.replace(",", "")
    whole, _, frac = v.partition(".")
    frac = (frac + "000")[:3]
    cents = int(whole or "0") * 100 + round(int(frac) / 10)
    return -cents if negative else cents


def parse_date(value: str, fmt: str) -> str | None:
    v = (value or "").strip()
    if not v:
        return None
    # "2026-10-01 13:24:48" / "2026-10-01T13:24" -> just the date part
    v = re.split(r"[ T]", v, maxsplit=1)[0]
    try:
        return datetime.strptime(v, fmt).date().isoformat()
    except ValueError:
        return None


def guess_date_format(values: list[str]) -> str:
    values = [v for v in values if v.strip()][:20]
    best, best_ok = DATE_FORMATS[0], -1
    for fmt in DATE_FORMATS:
        ok = sum(1 for v in values if parse_date(v, fmt))
        if ok > best_ok:  # first format wins a tie: Swiss day-first before US month-first
            best, best_ok = fmt, ok
    return best


def guess_decimal(values: list[str]) -> str:
    comma = sum(1 for v in values if re.search(r",\d{1,2}\s*-?$", v.strip()))
    dot = sum(1 for v in values if re.search(r"\.\d{1,2}\s*-?$", v.strip()))
    return "," if comma > dot else "."


# ---------------------------------------------------------------- guessing a mapping

_NAMES = {
    "date": r"^(buchungs)?datum$|^date$|transaction date|booking date|buchungstag|^datum\b|^date\b|abschlussdatum|started date|completed date",
    "valuta": r"valuta|value date|wertstellung",
    "amount": r"^betrag|^amount|^summe|^total|betrag \(chf\)|amount \(chf\)|^chf$",
    "debit": r"belastung|^debit|^soll|lastschrift|ausgang|^out",
    "credit": r"gutschrift|^credit|^haben|eingang|^in$",
    "text": r"buchungstext|beschreibung|description|details|^text|merchant|händler|empfänger|auftraggeber|verwendungszweck|mitteilung|zahlungsempfänger|name|payee|counterparty|reference",
    "currency": r"^währung|^currency|^whg",
    "id": r"transaction ?id|transaktions-?id|^id$|referenz|reference number",
}


def _find(header: list[str], key: str, exclude: set[int] = frozenset()) -> int | None:
    pat = re.compile(_NAMES[key], re.I)
    for i, h in enumerate(header):
        if i not in exclude and pat.search(h.strip()):
            return i
    return None


def guess_mapping(header: list[str], data: list[list[str]]) -> dict:
    col = lambda i: [r[i] for r in data if i is not None and i < len(r)]  # noqa: E731
    date_col = _find(header, "date")
    if date_col is None:  # no label: the first column full of dates
        date_col = next((i for i in range(len(header)) if col(i) and all(_looks_like_data(v) for v in col(i)[:5] if v)), 0)
    debit, credit = _find(header, "debit"), _find(header, "credit")
    amount = _find(header, "amount", {date_col})
    split = debit is not None and credit is not None and debit != credit
    amount_values = col(debit) + col(credit) if split else col(amount if amount is not None else -1)
    used = {date_col, debit, credit, amount, _find(header, "valuta")}
    text_cols = [i for i, h in enumerate(header) if i not in used and re.search(_NAMES["text"], h.strip(), re.I)]
    if not text_cols:  # the column with the longest texts
        lengths = {i: sum(len(v) for v in col(i)) for i in range(len(header)) if i not in used}
        text_cols = [max(lengths, key=lengths.get)] if lengths else []
    signed = [parse_amount(v, guess_decimal(amount_values)) for v in amount_values]
    negatives = sum(1 for v in signed if v is not None and v < 0)
    positives = sum(1 for v in signed if v is not None and v > 0)
    return {
        "date_col": date_col,
        "date_format": guess_date_format(col(date_col)),
        "amount_mode": "split" if split else "signed",
        "amount_col": None if split else amount,
        "debit_col": debit if split else None,
        "credit_col": credit if split else None,
        # mostly positive amounts in one column: probably a card export where a purchase is positive
        "out_sign": "positive" if not split and positives > negatives else "negative",
        "decimal": guess_decimal(amount_values),
        "text_cols": text_cols,
        "currency_col": _find(header, "currency"),
        "id_col": _find(header, "id"),
    }


def preview(text: str, delimiter: str | None = None, header_row: int | None = None, mapping: dict | None = None) -> dict:
    delimiter = delimiter or guess_delimiter(text)
    rows = split_rows(text, delimiter)
    if not rows:
        raise MappingError("The file is empty.")
    if header_row is None:
        header_row = guess_header_row(rows)
    header_row = max(0, min(header_row, len(rows) - 1))
    header = rows[header_row]
    data = [r for r in rows[header_row + 1 :] if any(r)]
    out = {
        "delimiter": delimiter,
        "header_row": header_row,
        "headers": header,
        "signature": signature(header),
        "top": [r for r in rows[: header_row + 1]][-6:],  # the lines above (and including) the header
        "rows": data[:PREVIEW_ROWS],
        "row_count": len(data),
        "guess": guess_mapping(header, data[:50]),
    }
    if mapping:
        cfg = {**mapping, "delimiter": delimiter, "header_row": header_row}
        try:
            txs, skipped = parse_rows(rows, cfg)
            out["sample"] = [
                {"date": t["date"], "text": t["raw_text"], "merchant": t["merchant"], "amount": t["amount_cents"] / 100,
                 "currency": t["currency"]}
                for t in txs[:PREVIEW_ROWS]
            ]
            out["parsed"] = len(txs)
            out["skipped"] = skipped
        except MappingError as e:
            out["mapping_error"] = str(e)
    return out


# ---------------------------------------------------------------- applying a mapping

# booking-type words banks put in front of the merchant ("KAUF/DIENSTLEISTUNG VOM 27.10.2026 KARTEN NR. XXXX1234 COOP")
_BOOKING_PREFIX = re.compile(
    r"^(?:(?:kauf/dienstleistung|kauf/online-?shopping|online-?shopping|bargeldbezug|einkauf) vom \S+"
    r"(?: karten ?nr\.? \S+)?|kartenbezug|kartenzahlung|karteneinkauf|debit card purchase|card payment(?: to)?|"
    r"e-banking(?:-| )auftrag|giro (?:post|bank|aus konto|international)|zahlung(?:sauftrag)?|"
    r"lastschrift|gutschrift(?: von)?|dauerauftrag|purchase)\s*[:/-]?\s*",
    re.I,
)
_TWINT_PERSON = re.compile(r"twint.*?\b(?:(?P<from>von|from)|(?P<to>an|to))\s+(?P<name>[^,;/]+)", re.I)


def merchant_from_text(text: str) -> str:
    m = _TWINT_PERSON.search(text)
    if m:
        name = m["name"].strip()
        name = name.title() if name.isupper() else name
        return f"TWINT {'from' if m['from'] else 'to'} {name}"
    rest = text
    for _ in range(2):  # "GIRO POST ZAHLUNG ..." has two
        rest = _BOOKING_PREFIX.sub("", rest).strip()
    return clean_merchant(rest or text)


_CASH = re.compile(r"bancomat|geldautomat|\batm\b|bargeld|cash withdrawal|bezug bar", re.I)
_TWINT = re.compile(r"\btwint\b", re.I)


def _tx_type(kind: str, cents: int, text: str) -> str:
    if _CASH.search(text):
        return "cash"
    if kind == "card":
        return "card" if cents < 0 else "card_payment"
    if _TWINT_PERSON.search(text):
        return "p2p_out" if cents < 0 else "p2p_in"
    if _TWINT.search(text):
        return "twint" if cents < 0 else "p2p_in"
    return "payment" if cents < 0 else "incoming"


def _cell(row: list[str], i) -> str:
    return row[i] if isinstance(i, int) and 0 <= i < len(row) else ""


def validate(cfg: dict) -> None:
    if not isinstance(cfg.get("date_col"), int):
        raise MappingError("Choose the date column.")
    if cfg.get("date_format") not in DATE_FORMATS:
        raise MappingError("Choose a date format.")
    if cfg.get("amount_mode") == "split":
        if not isinstance(cfg.get("debit_col"), int) or not isinstance(cfg.get("credit_col"), int):
            raise MappingError("Choose both the money-out and the money-in column.")
    elif not isinstance(cfg.get("amount_col"), int):
        raise MappingError("Choose the amount column.")
    if not cfg.get("text_cols"):
        raise MappingError("Choose at least one text column.")


def parse_rows(rows: list[list[str]], cfg: dict) -> tuple[list[dict], int]:
    validate(cfg)
    kind = cfg.get("account_kind") or "bank"
    dec = cfg.get("decimal") or "."
    out, skipped = [], 0
    seen: Counter = Counter()
    for row in rows[cfg["header_row"] + 1 :]:
        if not any(row):
            continue
        date = parse_date(_cell(row, cfg["date_col"]), cfg["date_format"])
        if cfg.get("amount_mode") == "split":
            debit = parse_amount(_cell(row, cfg["debit_col"]), dec)
            credit = parse_amount(_cell(row, cfg["credit_col"]), dec)
            cents = None if debit is None and credit is None else abs(credit or 0) - abs(debit or 0)
        else:
            cents = parse_amount(_cell(row, cfg["amount_col"]), dec)
            if cents is not None and cfg.get("out_sign") == "positive":
                cents = -cents
        if not date or cents is None:
            skipped += 1  # totals, footers, empty or pending lines
            continue
        text = " · ".join(_cell(row, i) for i in cfg["text_cols"] if _cell(row, i)) or "Unknown"
        ext = _cell(row, cfg.get("id_col")).strip()
        if ext:
            ext_id = f"id:{ext}"
        else:
            # no id: the whole line. Identical lines in one file (two coffees, same day, same price)
            # are numbered, so they stay two transactions and still match on a re-import.
            fp = "|".join(row)
            seen[fp] += 1
            ext_id = hashlib.sha1(f"{fp}#{seen[fp]}".encode()).hexdigest()
        currency = normalize_currency(_cell(row, cfg.get("currency_col"))) or cfg.get("currency") or "CHF"
        out.append(
            {
                "external_id": ext_id,
                "date": date,
                "amount_cents": cents,
                "currency": currency,
                "raw_text": re.sub(r"\s+", " ", text).strip(),
                "merchant": merchant_from_text(text.split(" · ")[0]),
                "tx_type": _tx_type(kind, cents, text),
            }
        )
    return out, skipped


# ---------------------------------------------------------------- saved formats

def list_profiles(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT id, name, signature, config, created_at FROM csv_profiles ORDER BY name").fetchall()
    return [{**{k: r[k] for k in ("id", "name", "signature", "created_at")}, "config": json.loads(r["config"])} for r in rows]


def find_profile(conn: sqlite3.Connection, text: str) -> dict | None:
    for p in list_profiles(conn):
        cfg = p["config"]
        rows = split_rows(text, cfg["delimiter"])
        if len(rows) > cfg["header_row"] and signature(rows[cfg["header_row"]]) == p["signature"]:
            return p
    return None


def save_profile(conn: sqlite3.Connection, name: str, sig: str, cfg: dict) -> int:
    validate(cfg)
    if cfg.get("delimiter") not in DELIMITERS:
        raise MappingError("Unknown separator.")
    if cfg.get("account_kind") not in ("bank", "card") or not (cfg.get("account_name") or "").strip():
        raise MappingError("Name the account and say whether it's a bank account or a card.")
    data = json.dumps(cfg)
    # one format per header: setting it up again replaces the old one
    conn.execute("DELETE FROM csv_profiles WHERE signature = ?", (sig,))
    cur = conn.execute(
        "INSERT INTO csv_profiles(name, signature, config) VALUES (?, ?, ?) "
        "ON CONFLICT(name) DO UPDATE SET signature = excluded.signature, config = excluded.config",
        (name.strip(), sig, data),
    )
    return cur.lastrowid


def delete_profile(conn: sqlite3.Connection, profile_id: int) -> None:
    conn.execute("DELETE FROM csv_profiles WHERE id = ?", (profile_id,))
