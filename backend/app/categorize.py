import re
import sqlite3
from dataclasses import dataclass


@dataclass
class CompiledRule:
    id: int
    regex: re.Pattern
    category_id: int
    merchant_only: bool = False
    amount_min_cents: int | None = None  # size of the amount (sign ignored), inclusive
    amount_max_cents: int | None = None  # exclusive

    def matches(self, merchant: str, raw_text: str, amount_cents: int) -> bool:
        size = abs(amount_cents)
        if self.amount_min_cents is not None and size < self.amount_min_cents:
            return False
        if self.amount_max_cents is not None and size >= self.amount_max_cents:
            return False
        if self.merchant_only:
            return bool(self.regex.fullmatch(merchant))
        return bool(self.regex.search(f"{merchant} {raw_text}"))


def compile_rule(pattern: str, match_type: str) -> re.Pattern:
    """match_type: 'contains' (text anywhere), 'regex', or 'merchant' (exact merchant name)."""
    if match_type == "regex":
        return re.compile(pattern, re.I)
    return re.compile(re.escape(pattern.strip()), re.I)


def load_rules(conn: sqlite3.Connection) -> list[CompiledRule]:
    rows = conn.execute(
        """SELECT id, pattern, match_type, category_id, amount_min_cents, amount_max_cents FROM rules
           ORDER BY CASE source WHEN 'user' THEN 0 ELSE 1 END, priority DESC,
                    -- a rule with an amount limit is more specific than the same rule without
                    CASE WHEN amount_min_cents IS NULL AND amount_max_cents IS NULL THEN 1 ELSE 0 END,
                    -- "merchant is" names one merchant exactly: more specific than text or regex matches
                    CASE match_type WHEN 'merchant' THEN 0 ELSE 1 END,
                    length(pattern) DESC, id"""
    ).fetchall()
    rules = []
    for r in rows:
        try:
            rules.append(
                CompiledRule(
                    r["id"],
                    compile_rule(r["pattern"], r["match_type"]),
                    r["category_id"],
                    merchant_only=r["match_type"] == "merchant",
                    amount_min_cents=r["amount_min_cents"],
                    amount_max_cents=r["amount_max_cents"],
                )
            )
        except re.error:
            continue  # invalid user regex: ignore rather than break imports
    return rules


def categorize(rules: list[CompiledRule], merchant: str, raw_text: str, amount_cents: int) -> int | None:
    for rule in rules:
        if rule.matches(merchant, raw_text, amount_cents):
            return rule.category_id
    return None


def recategorize_all(conn: sqlite3.Connection) -> int:
    """Re-applies the rules to every transaction that wasn't categorized by hand."""
    rules = load_rules(conn)
    rows = conn.execute(
        "SELECT id, merchant, raw_text, amount_cents, category_id FROM transactions WHERE category_source IS NULL OR category_source = 'rule'"
    ).fetchall()
    changed = 0
    for r in rows:
        cat = categorize(rules, r["merchant"], r["raw_text"], r["amount_cents"])
        if cat != r["category_id"]:
            changed += 1
        conn.execute(
            "UPDATE transactions SET category_id = ?, category_source = ? WHERE id = ?",
            (cat, "rule" if cat else None, r["id"]),
        )
    return changed
