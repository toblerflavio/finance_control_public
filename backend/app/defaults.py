"""Default categories, categorization rules and merchant aliases.

Rules match (case-insensitive) against "<merchant> <original booking text>".
Higher priority wins; user rules always rank above defaults.
Edit freely - defaults are only inserted when missing, so your changes in the UI stay.
"""

import sqlite3

CATEGORIES: list[tuple[str, str]] = [
    # expenses
    ("Groceries", "expense"),
    ("Restaurants & Takeaway", "expense"),
    ("Public Transport", "expense"),
    ("Car & Parking", "expense"),
    ("Health & Insurance", "expense"),
    ("Telecom & Internet", "expense"),
    ("Housing & Utilities", "expense"),
    ("Subscriptions & Digital", "expense"),
    ("Hobbies & Games", "expense"),
    ("Shopping & Clothing", "expense"),
    ("Leisure & Travel", "expense"),
    ("Gifts", "expense"),  # no rules: presents can't be told apart from other purchases
    ("Taxes & Government", "expense"),
    ("Donations", "expense"),
    ("Cash Withdrawals", "expense"),
    ("TWINT to People", "expense"),
    ("Other Expenses", "expense"),
    # income
    ("Salary", "income"),
    ("TWINT from People", "income"),
    ("Other Income", "income"),
    # savings / transfers
    ("Savings & Pension", "savings"),
    ("Credit Card Bill", "transfer"),
]

# (regex, category, priority). \b keeps short words like "salt" or "spar" from
# matching inside other words.
RULES: list[tuple[str, str, int]] = [
    # structural bank texts first - these define what a booking *is*
    # moves between own accounts = savings account / pillar 3a (out: put aside, in: taken back)
    (r"übertrag (auf|von) ", "Savings & Pension", 100),
    (r"viseca payment|ihre zahlung - danke|payment received|zahlung erhalten|zahlungseingang - danke", "Credit Card Bill", 100),
    (r"#?häschcash", "Savings & Pension", 100),
    (r"pensionskasse|\b3a\b|vorsorge", "Savings & Pension", 50),
    (r"bancomat-bezug", "Cash Withdrawals", 100),
    (r"twint-belastung", "TWINT to People", 90),
    (r"twint-gutschrift", "TWINT from People", 90),
    (r"\blohn\b|salär|gehalt", "Salary", 40),
    (r"zahlungseingang", "Other Income", 1),
    # groceries
    (r"\bmigros\b|\bcoop\b|\bdenner\b|\baldi\b|\blidl\b|\bvolg\b|\bspar\b|\bedeka\b|\blandi\b|\bavec\b|\brewe\b|\bbilla\b", "Groceries", 10),
    # restaurants / takeaway
    (r"mcdonald|just ?eat|burger king|\bkfc\b|starbucks|\bsubway\b|restaurant|pizzeria|\bcaf[eé]\b|raststätte|gastronomie|gast ?wirt|b[aä]ckerei|selecta|uber ?eats|smood", "Restaurants & Takeaway", 10),
    # transport
    (r"\bsbb\b|db vertrieb|deutsche bahn|postauto|\bzvv\b|ostwind|\böbb\b|flixbus|\btrainline\b", "Public Transport", 10),
    (r"parkin|easypark|contipark|garage|tankstelle|\bshell\b|\bbp\b|\bavia\b|socar|migrol|\beni\b|strassenverkehrsamt|vignette", "Car & Parking", 10),
    # health & insurance
    (r"kranken|\bcss\b|helsana|swica|sanitas|visana|\bkpt\b|concordia|assura|apotheke|drogerie|\barzt\b|zahnarzt|mobiliar|\baxa\b|allianz|zurich versicherung|generali", "Health & Insurance", 10),
    (r"swisscom|sunrise|\bsalt\b|yallo|wingo|\bquickline\b|\binit7\b", "Telecom & Internet", 10),
    (r"serafe|\bmiete\b|\bsak\b|elektrizit|energie|wasserwerk|verwaltung|immobilien", "Housing & Utilities", 10),
    # digital
    (r"patreon|subscribestar|youtube|netflix|spotify|disney|twitch|apple\.com|itunes|google|microsoft|amazon prime|prime video|openai|anthropic|chatgpt|\bdazn\b|\bsky\b", "Subscriptions & Digital", 10),
    (r"games workshop|warhammer|\bsteam\b|playstation|nintendo|xbox|epic games", "Hobbies & Games", 15),
    (r"c&a|h&m|zalando|galaxus|digitec|manor|\bikea\b|interdiscount|media ?markt|amazon|\bzara\b|decathlon|ochsner|aliexpress|temu", "Shopping & Clothing", 10),
    (r"europa-? ?park|tierpark|\bzoo\b|hotel|\bkino\b|cinema|pathé|booking\.com|airbnb|easyjet|swiss intl|\bmuseum\b|bergbahn", "Leisure & Travel", 10),
    (r"gemeinde|steueramt|steuerverwaltung|\bkanton\b|stadt ", "Taxes & Government", 10),
    (r"donation|spende", "Donations", 20),
]

# Canonical merchant names: (regex on the cleaned name, canonical name)
MERCHANT_ALIASES: list[tuple[str, str]] = [
    (r"^coop pronto", "Coop Pronto"),
    (r"^coop\b|^coop-", "Coop"),
    (r"migros", "Migros"),
    (r"mcdonald", "McDonald's"),
    (r"just ?eat", "Just Eat"),
    (r"\bavec\b", "avec"),
    (r"sbb", "SBB"),
    (r"swisscom", "Swisscom"),
    (r"css kranken", "CSS Krankenversicherung"),
    (r"viseca", "Viseca"),
    (r"parkingpay", "ParkingPay"),
    (r"easypark", "EasyPark"),
    (r"games workshop|^warhammer", "Games Workshop"),
    (r"youtube ?premium", "YouTube Premium"),
    (r"^wl steam|steam purchase", "Steam"),
    (r"europa-? ?park", "Europa-Park"),
    (r"deutsche bahn|db vertrieb", "Deutsche Bahn"),
]


def seed_defaults(conn: sqlite3.Connection) -> None:
    for name, kind in CATEGORIES:
        conn.execute("INSERT OR IGNORE INTO categories(name, kind) VALUES (?, ?)", (name, kind))
    has_defaults = conn.execute("SELECT 1 FROM rules WHERE source = 'default' LIMIT 1").fetchone()
    if has_defaults:
        return
    cat_ids = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM categories")}
    for pattern, category, priority in RULES:
        conn.execute(
            "INSERT INTO rules(pattern, match_type, category_id, priority, source) VALUES (?, 'regex', ?, ?, 'default')",
            (pattern, cat_ids[category], priority),
        )
