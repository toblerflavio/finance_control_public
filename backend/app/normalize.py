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
        name = name.title()
    return name
