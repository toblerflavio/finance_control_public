"""Turns raw booking texts like "Coop-1234 Bern" or "SUMUP *BURGERBAR ZH" into
stable merchant names so purchases at the same place group together."""

import re

from .defaults import MERCHANT_ALIASES

_ALIASES = [(re.compile(p, re.I), name) for p, name in MERCHANT_ALIASES]
_PREFIXES = re.compile(r"^(sumup|wl|paypal|sq|zettle|nyx|google|apple\.com/bill)\s*\*\s*", re.I)
_NOISE_TOKEN = re.compile(r"^[\d.\-/#*]+$|^[A-Z]?\.?\d[\d.\-]*$")


def clean_merchant(text: str) -> str:
    name = re.sub(r"\s+", " ", text or "").strip()
    if not name:
        return "Unknown"
    for pattern, canonical in _ALIASES:
        if pattern.search(name):
            return canonical
    name = _PREFIXES.sub("", name)
    # drop store numbers / terminal ids ("101.07 avec", "Coop Pronto 1234")
    tokens = [t for t in name.split(" ") if not _NOISE_TOKEN.match(t)]
    name = " ".join(tokens).strip(" -*") or name
    for pattern, canonical in _ALIASES:
        if pattern.search(name):
            return canonical
    if name.isupper() and len(name) > 3:
        name = smart_title(name)
    return name


# words that keep their own spelling when an ALL-CAPS name is title-cased
_KEEP_UPPER = {"ag", "sa", "kg", "se", "ch", "llc", "ltd", "sbb", "ups", "dhl", "tcs", "ikea", "bmw", "vw", "usa", "uk"}
_SPECIAL = {"gmbh": "GmbH", "sàrl": "Sàrl", "sarl": "Sàrl"}
_SMALL = {"und", "la", "le", "les", "et", "der", "die", "das", "für", "fuer", "von", "im", "am", "an", "of", "and", "the"}
# a country code at the end of a card booking ("… De", "… Gb")
_COUNTRIES = {"de", "at", "ch", "li", "fr", "it", "nl", "be", "lu", "es", "pt", "ie", "gb", "uk", "us", "se", "dk", "no", "fi", "pl", "cz"}


def smart_title(name: str) -> str:
    """"SCHWEIZERISCHE MOBILIAR AG" -> "Schweizerische Mobiliar AG" (not "... Ag")."""
    words = name.title().split(" ")
    out = []
    for i, w in enumerate(words):
        key = w.lower().strip(".,()")
        if key in _SPECIAL:
            w = w.lower().replace(key, _SPECIAL[key])
        elif key in _KEEP_UPPER:
            w = w.upper()
        elif i == len(words) - 1 and i > 0 and len(key) == 2 and key in _COUNTRIES:
            w = w.upper()
        elif i > 0 and key in _SMALL:
            w = w.lower()
        out.append(w)
    return " ".join(out)


def preferred_spelling(counts: dict[str, int]) -> str:
    """Several spellings of one merchant that differ only in capital letters: pick one.
    A spelling that str.title() would change ("StreamFlix", "… AG", "… und …") was written
    by a person, not produced by title-casing, so it wins; then the most common one."""
    return max(counts, key=lambda s: (s != s.title(), counts[s], s))
