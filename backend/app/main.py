import json
import re
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Literal

from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import analytics, compare, csvmap, eating, fx, patterns, savings
from .categorize import CompiledRule, compile_rule, recategorize_all
from .db import init_db, reset_data, session, set_setting
from .importer import NeedsMapping, import_file
from .parsers import ImportFormatError, decode
from .recurring import detect_from_db, services_overview

@asynccontextmanager
async def lifespan(_app):
    init_db()
    yield


app = FastAPI(title="Finance Control", lifespan=lifespan)


def _cents(v: int | None) -> float | None:
    return None if v is None else v / 100


# ------------------------------------------------------------------ import

@app.post("/api/import")
async def upload(files: list[UploadFile] = File(...)):
    results = []
    for f in files:
        content = await f.read()
        try:
            with session() as conn:
                results.append({"file": f.filename, "ok": True, **import_file(conn, f.filename or "upload", content)})
        except NeedsMapping as e:
            results.append({"file": f.filename, "ok": False, "needs_mapping": True, "preview": e.preview,
                            "error": "This format is new. Tell the app once which column is what."})
        except ImportFormatError as e:
            results.append({"file": f.filename, "ok": False, "error": str(e)})
    return results


def _mapping(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "mapping is not valid JSON")
    if not isinstance(value, dict):
        raise HTTPException(400, "mapping must be an object")
    return value


@app.post("/api/import/preview")
async def import_preview(
    file: UploadFile = File(...),
    delimiter: str | None = Form(None),
    header_row: int | None = Form(None, ge=0, le=1000),
    mapping: str | None = Form(None),
):
    """The first lines of an unknown CSV, a guessed mapping and, with a mapping, how the transactions come out."""
    if delimiter is not None and delimiter not in csvmap.DELIMITERS:
        raise HTTPException(400, "unknown separator")
    text = decode(await file.read())
    try:
        return csvmap.preview(text, delimiter, header_row, _mapping(mapping))
    except csvmap.MappingError as e:
        raise HTTPException(400, str(e))


@app.get("/api/import/formats")
def import_formats():
    with session() as conn:
        return csvmap.list_profiles(conn)


@app.post("/api/import/formats")
async def import_format_save(file: UploadFile = File(...), name: str = Form(..., min_length=1, max_length=80), mapping: str = Form(...)):
    """Save the format of this file and import it."""
    cfg = _mapping(mapping) or {}
    content = await file.read()
    if cfg.get("delimiter") not in csvmap.DELIMITERS or not isinstance(cfg.get("header_row"), int):
        raise HTTPException(400, "separator and header row are needed")
    rows = csvmap.split_rows(decode(content), cfg["delimiter"])
    if len(rows) <= cfg["header_row"]:
        raise HTTPException(400, "header row is outside the file")
    try:
        with session() as conn:
            csvmap.save_profile(conn, name, csvmap.signature(rows[cfg["header_row"]]), cfg)
        with session() as conn:
            return {"file": file.filename, "ok": True, **import_file(conn, file.filename or "upload", content)}
    except csvmap.MappingError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/import/formats/{profile_id}")
def import_format_delete(profile_id: int):
    with session() as conn:
        csvmap.delete_profile(conn, profile_id)
    return {"ok": True}


@app.get("/api/imports")
def list_imports():
    with session() as conn:
        rows = conn.execute(
            """SELECT i.*, a.name AS account,
                      (SELECT MIN(date) FROM transactions WHERE import_id = i.id) AS date_from,
                      (SELECT MAX(date) FROM transactions WHERE import_id = i.id) AS date_to
               FROM imports i JOIN accounts a ON a.id = i.account_id ORDER BY i.id DESC"""
        ).fetchall()
        return [dict(r) for r in rows]


# ------------------------------------------------------------------ currency

@app.get("/api/currency")
def currency_status():
    with session() as conn:
        return fx.status(conn)


class MainCurrency(BaseModel):
    main: str = Field(min_length=3, max_length=3)


@app.put("/api/currency")
def currency_set(body: MainCurrency):
    try:
        with session() as conn:
            fx.set_main(conn, body.main.upper())
            recategorize_all(conn)  # rule amount limits are in the main currency
            return fx.status(conn)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except fx.RatesUnavailable as e:
        raise HTTPException(503, str(e))


@app.post("/api/currency/rates")
def currency_rates():
    """Download missing exchange rates (e.g. after importing offline) and convert again."""
    try:
        with session() as conn:
            fx.update_rates(conn)
            fx.recalculate(conn)
            recategorize_all(conn)  # rule amount limits are in the main currency
            return fx.status(conn)
    except fx.RatesUnavailable as e:
        raise HTTPException(503, str(e))


class ResetRequest(BaseModel):
    confirm: Literal["delete"]  # typed by you on the Import page
    everything: bool = False  # also categories, rules, saved formats and settings


@app.post("/api/reset")
def reset(body: ResetRequest):
    reset_data(body.everything)
    return {"ok": True}


@app.delete("/api/imports/{import_id}")
def delete_import(import_id: int):
    with session() as conn:
        conn.execute("DELETE FROM transactions WHERE import_id = ?", (import_id,))
        conn.execute("DELETE FROM imports WHERE id = ?", (import_id,))
    return {"ok": True}


# ------------------------------------------------------------------ transactions

@app.get("/api/accounts")
def accounts():
    with session() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM accounts ORDER BY id")]


@app.get("/api/data-status")
def data_status():
    """Newest transaction per account, so the UI can show how current each source is."""
    with session() as conn:
        rows = conn.execute(
            """SELECT a.id, a.name, a.kind, MAX(t.date) AS last_date, COUNT(t.id) AS n
               FROM accounts a LEFT JOIN transactions t ON t.account_id = a.id
               GROUP BY a.id ORDER BY a.kind, a.id"""
        ).fetchall()
        return [dict(r) for r in rows if r["n"]]


@app.get("/api/transactions")
def transactions(
    month: str | None = Query(None, pattern=r"^\d{4}(-\d{2}|-W\d{2})?$"),  # a week, a month or a whole year
    category_id: int | None = None,
    uncategorized: bool = False,
    account_id: int | None = None,
    merchant: str | None = None,
    q: str | None = None,
    limit: int = Query(5000, le=20000),
):
    where, params = [], []
    if month:
        _check_week(month)
        start, end = analytics.period_bounds(month)
        where += ["t.date >= ?", "t.date < ?"]
        params += [start, end]
    if uncategorized:
        where.append("t.category_id IS NULL")
    elif category_id is not None:
        where.append("t.category_id = ?")
        params.append(category_id)
    if account_id is not None:
        where.append("t.account_id = ?")
        params.append(account_id)
    if merchant:
        where.append("t.merchant = ?")
        params.append(merchant)
    if q:
        where.append("(t.merchant LIKE ? OR t.raw_text LIKE ? OR t.note LIKE ?)")
        params += [f"%{q}%"] * 3
    sql = f"""SELECT t.*, a.name AS account, c.name AS category, c.kind AS category_kind
              FROM transactions t JOIN accounts a ON a.id = t.account_id
              LEFT JOIN categories c ON c.id = t.category_id
              {"WHERE " + " AND ".join(where) if where else ""}
              ORDER BY t.date DESC, t.id DESC LIMIT ?"""
    with session() as conn:
        rows = conn.execute(sql, [*params, limit]).fetchall()
    return [
        {
            "id": r["id"],
            "date": r["date"],
            "account": r["account"],
            "merchant": r["merchant"],
            "raw_text": r["raw_text"],
            "amount": _cents(r["amount_cents"]),
            "orig_amount": _cents(r["orig_amount_cents"]),
            "orig_currency": r["orig_currency"],
            # what moved on the account, when its currency isn't the main currency
            "account_amount": _cents(r["account_amount_cents"]),
            "account_currency": r["currency"],
            "fx_pending": bool(r["fx_pending"]),
            "tx_type": r["tx_type"],
            "category_id": r["category_id"],
            "category": r["category"],
            "category_kind": r["category_kind"],
            "category_source": r["category_source"],
            "note": r["note"],
        }
        for r in rows
    ]


class TxUpdate(BaseModel):
    category_id: int | None = None
    note: str | None = None
    # also create a rule "<merchant> -> category" and apply it everywhere
    remember: bool = False


@app.patch("/api/transactions/{tx_id}")
def update_transaction(tx_id: int, body: TxUpdate):
    with session() as conn:
        tx = conn.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,)).fetchone()
        if not tx:
            raise HTTPException(404)
        fields = body.model_fields_set
        if "note" in fields:
            conn.execute("UPDATE transactions SET note = ? WHERE id = ?", (body.note, tx_id))
        changed = 0
        if "category_id" in fields:
            if body.remember and body.category_id is not None:
                # rules with an amount limit for this merchant stay: they still win for their amounts
                conn.execute(
                    """DELETE FROM rules WHERE source = 'user' AND match_type = 'merchant' AND pattern = ?
                       AND amount_min_cents IS NULL AND amount_max_cents IS NULL""",
                    (tx["merchant"],),
                )
                conn.execute(
                    "INSERT INTO rules(pattern, match_type, category_id, priority, source) VALUES (?, 'merchant', ?, 0, 'user')",
                    (tx["merchant"], body.category_id),
                )
                # the rule takes over: other manual choices for this merchant are replaced too
                conn.execute(
                    "UPDATE transactions SET category_source = 'rule' WHERE merchant = ?", (tx["merchant"],)
                )
                changed = recategorize_all(conn)
            else:
                conn.execute(
                    "UPDATE transactions SET category_id = ?, category_source = ? WHERE id = ?",
                    (body.category_id, "manual" if body.category_id is not None else None, tx_id),
                )
    return {"ok": True, "recategorized": changed}


class BulkCategory(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5000)
    category_id: int | None


@app.post("/api/transactions/bulk-category")
def bulk_category(body: BulkCategory):
    """Set the category of the selected transactions by hand (rules won't change them afterwards).
    Uncategorized (None) hands them back to the rules."""
    with session() as conn:
        if body.category_id is not None and not conn.execute(
            "SELECT 1 FROM categories WHERE id = ?", (body.category_id,)
        ).fetchone():
            raise HTTPException(404, "category not found")
        marks = ",".join("?" * len(body.ids))
        if body.category_id is None:
            conn.execute(f"UPDATE transactions SET category_source = 'rule' WHERE id IN ({marks})", body.ids)
            recategorize_all(conn)
        else:
            conn.execute(
                f"UPDATE transactions SET category_id = ?, category_source = 'manual' WHERE id IN ({marks})",
                [body.category_id, *body.ids],
            )
        n = conn.execute(f"SELECT COUNT(*) FROM transactions WHERE id IN ({marks})", body.ids).fetchone()[0]
    return {"ok": True, "updated": n}


# ------------------------------------------------------------------ categories & rules

CategoryKind = Literal["expense", "income", "savings", "transfer"]


class CategoryIn(BaseModel):
    name: str
    kind: CategoryKind


@app.get("/api/categories")
def categories():
    with session() as conn:
        rows = conn.execute(
            """SELECT c.*, (SELECT COUNT(*) FROM transactions t WHERE t.category_id = c.id) AS tx_count
               FROM categories c ORDER BY CASE c.kind WHEN 'expense' THEN 0 WHEN 'income' THEN 1
               WHEN 'savings' THEN 2 ELSE 3 END, c.name"""
        ).fetchall()
        return [dict(r) for r in rows]


@app.post("/api/categories")
def create_category(body: CategoryIn):
    with session() as conn:
        try:
            cur = conn.execute("INSERT INTO categories(name, kind) VALUES (?, ?)", (body.name.strip(), body.kind))
        except Exception:
            raise HTTPException(400, "A category with that name already exists")
        return {"id": cur.lastrowid}


@app.put("/api/categories/{cat_id}")
def update_category(cat_id: int, body: CategoryIn):
    with session() as conn:
        conn.execute("UPDATE categories SET name = ?, kind = ? WHERE id = ?", (body.name.strip(), body.kind, cat_id))
    return {"ok": True}


@app.delete("/api/categories/{cat_id}")
def delete_category(cat_id: int):
    with session() as conn:
        conn.execute("DELETE FROM categories WHERE id = ?", (cat_id,))
        recategorize_all(conn)
    return {"ok": True}


class RuleIn(BaseModel):
    pattern: str
    match_type: Literal["contains", "regex", "merchant"] = "contains"
    category_id: int
    priority: int = 0
    # optional amount limits in cents, sign ignored: from min (inclusive) up to below max
    amount_min_cents: int | None = Field(default=None, ge=0)
    amount_max_cents: int | None = Field(default=None, gt=0)


@app.get("/api/rules")
def rules():
    with session() as conn:
        rows = conn.execute(
            """SELECT r.*, c.name AS category FROM rules r JOIN categories c ON c.id = r.category_id
               ORDER BY CASE r.source WHEN 'user' THEN 0 ELSE 1 END, r.priority DESC, r.id DESC"""
        ).fetchall()
        return [dict(r) for r in rows]


def _validate_rule(body: RuleIn) -> None:
    if not body.pattern.strip():
        raise HTTPException(400, "Pattern must not be empty")
    try:
        compile_rule(body.pattern, body.match_type)
    except re.error as e:
        raise HTTPException(400, f"Invalid regex: {e}")
    if body.amount_min_cents is not None and body.amount_max_cents is not None and body.amount_min_cents >= body.amount_max_cents:
        raise HTTPException(400, "The lower amount limit must be below the upper one")


@app.post("/api/rules")
def create_rule(body: RuleIn):
    _validate_rule(body)
    with session() as conn:
        cur = conn.execute(
            """INSERT INTO rules(pattern, match_type, category_id, priority, source, amount_min_cents, amount_max_cents)
               VALUES (?, ?, ?, ?, 'user', ?, ?)""",
            (body.pattern.strip(), body.match_type, body.category_id, body.priority, body.amount_min_cents, body.amount_max_cents),
        )
        changed = recategorize_all(conn)
        return {"id": cur.lastrowid, "recategorized": changed}


@app.put("/api/rules/{rule_id}")
def update_rule(rule_id: int, body: RuleIn):
    _validate_rule(body)
    with session() as conn:
        conn.execute(
            """UPDATE rules SET pattern = ?, match_type = ?, category_id = ?, priority = ?,
                                amount_min_cents = ?, amount_max_cents = ? WHERE id = ?""",
            (body.pattern.strip(), body.match_type, body.category_id, body.priority,
             body.amount_min_cents, body.amount_max_cents, rule_id),
        )
        return {"recategorized": recategorize_all(conn)}


@app.delete("/api/rules/{rule_id}")
def delete_rule(rule_id: int):
    with session() as conn:
        conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,))
        return {"recategorized": recategorize_all(conn)}


@app.post("/api/rules/preview")
def preview_rule(body: RuleIn):
    """How many transactions would this rule match?"""
    _validate_rule(body)
    rule = CompiledRule(
        0, compile_rule(body.pattern, body.match_type), body.category_id, body.match_type == "merchant",
        body.amount_min_cents, body.amount_max_cents,
    )
    with session() as conn:
        rows = conn.execute("SELECT merchant, raw_text, amount_cents FROM transactions").fetchall()
    hits = [r["merchant"] for r in rows if rule.matches(r["merchant"], r["raw_text"], r["amount_cents"])]
    return {"matches": len(hits), "merchants": sorted(set(hits))[:20]}


# ------------------------------------------------------------------ analytics

@app.get("/api/months")
def months():
    with session() as conn:
        return analytics.months(conn)


PERIOD = r"^\d{4}(-\d{2}|-W\d{2})?$"  # a year, a month or an ISO week


@app.get("/api/weeks")
def weeks():
    with session() as conn:
        return analytics.weeks(conn)


@app.get("/api/trend/weeks")
def week_trend(
    weeks: int = Query(12, ge=1, le=104),
    category_id: int | None = None,
    until: str | None = Query(None, pattern=r"^\d{4}-W\d{2}$"),
):
    if until:
        _check_week(until)
    with session() as conn:
        return analytics.week_trend(conn, weeks, category_id, until)


@app.get("/api/compare")
def compare_months(month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$")):
    with session() as conn:
        return compare.compare(conn, month)


def _check_week(period: str | None) -> None:
    """'2026-W60' matches the pattern but isn't a week."""
    if period and analytics.is_week(period):
        try:
            analytics.week_start(period)
        except ValueError:
            raise HTTPException(422, f"no such week: {period}")


@app.get("/api/summary")
def summary(month: str = Query(..., pattern=PERIOD)):
    _check_week(month)
    with session() as conn:
        return analytics.summary(conn, month)


@app.get("/api/trend")
def trend(
    months: int = Query(12, ge=1, le=60),
    category_id: int | None = None,
    until: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"),
):
    with session() as conn:
        return analytics.trend(conn, months, category_id, until)


@app.get("/api/recurring")
def recurring():
    with session() as conn:
        return [asdict(r) for r in detect_from_db(conn)]


# ------------------------------------------------------------------ spending patterns

@app.get("/api/patterns")
def patterns_overview(year: int | None = None):
    """year omitted: the last 12 months of complete data."""
    with session() as conn:
        return patterns.overview(conn, year)


@app.get("/api/recurring/services")
def recurring_services():
    with session() as conn:
        return services_overview(conn)


class RecurringMark(BaseModel):
    merchant: str
    frequency: str
    amount: float
    status: Literal["new", "known", "ignored", "cancelled"]
    mark_id: int | None = None  # existing decision to update
    date: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")  # cancellation date, default today


@app.put("/api/recurring/mark")
def set_recurring_mark(body: RecurringMark):
    when = body.date or date.today().isoformat()
    with session() as conn:
        if body.status == "new":
            if body.mark_id is not None:
                conn.execute("DELETE FROM recurring_marks WHERE id = ?", (body.mark_id,))
        elif body.mark_id is not None:
            conn.execute(
                "UPDATE recurring_marks SET status = ?, amount = ?, frequency = ?, marked_at = ? WHERE id = ?",
                (body.status, body.amount, body.frequency, when, body.mark_id),
            )
        else:
            conn.execute(
                "INSERT INTO recurring_marks(merchant, frequency, amount, status, marked_at) VALUES (?, ?, ?, ?, ?)",
                (body.merchant, body.frequency, body.amount, body.status, when),
            )
    return {"ok": True}


# ------------------------------------------------------------------ savings

@app.get("/api/savings")
def savings_overview(year: int | None = None):
    with session() as conn:
        years = savings.years(conn)
        if not years:
            return {"years": [], "overview": None}
        y = year if year in years else years[0]
        return {"years": years, "overview": savings.year_overview(conn, y)}


class Rename(BaseModel):
    key: str
    label: str = Field(max_length=60)


@app.put("/api/savings/destination")
def rename_destination(body: Rename):
    with session() as conn:
        try:
            savings.rename_account(conn, body.key, body.label)
        except ValueError as e:
            raise HTTPException(400, str(e))
    return {"ok": True}


# ------------------------------------------------------------------ eating out

@app.get("/api/eating")
def eating_overview(year: int | None = None):
    with session() as conn:
        return eating.overview(conn, year)


class MealCompany(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5000)
    company: Literal["alone", "friends"] | None


@app.put("/api/eating/company")
def set_meal_company(body: MealCompany):
    with session() as conn:
        return {"updated": eating.set_company(conn, body.ids, body.company)}


class RepaymentLink(BaseModel):
    meal_id: int
    repayment_id: int


@app.post("/api/eating/repayments")
def link_repayment(body: RepaymentLink):
    with session() as conn:
        try:
            eating.link_repayment(conn, body.meal_id, body.repayment_id)
        except ValueError as e:
            raise HTTPException(400, str(e))
    return {"ok": True}


@app.delete("/api/eating/repayments/{repayment_id}")
def unlink_repayment(repayment_id: int):
    with session() as conn:
        eating.unlink_repayment(conn, repayment_id)
    return {"ok": True}


class AloneLimit(BaseModel):
    value: float | None = Field(None, ge=0, le=100000)


@app.put("/api/eating/alone-limit")
def set_alone_limit(body: AloneLimit):
    with session() as conn:
        set_setting(conn, eating.SETTING_ALONE_LIMIT, None if body.value is None else str(body.value))
    return {"ok": True}


# ------------------------------------------------------------------ frontend (built)

DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        file = DIST / path
        return FileResponse(file if path and file.is_file() else DIST / "index.html")
