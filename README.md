# Finance Control

A small personal finance tracker. It reads the exports of the **SGKB bank account** and the
**SGKB Visa card (Viseca)** out of the box, and the CSV export of **any other bank or card**
after you set up its columns once. Import the CSV exports from your e-banking and see where your money goes: spending by category,
recurring costs, eating out, savings and spending patterns.

> **Your data stays on your computer.** Everything is stored in one SQLite file on your machine.
> Nothing is sent anywhere. The one exception: if you import transactions in another currency,
> the app downloads the daily exchange rates for those dates (see [Currencies](#currencies)).
>
> **Run it only on your own computer.** The app has **no login**. It only listens on `127.0.0.1`
> (your own machine), and it must stay that way: never put it on a server or open it to your
> network or the internet, or anyone who reaches it can see your bank data.

## What you need

- **Python 3.10 or newer**
- **Node.js 22 or newer** (only to build the user interface)
- **Linux or macOS**, or **Windows with WSL** (the start script is a bash script)
- CSV exports of your bank account and/or credit card

## Install and start

```bash
git clone https://github.com/toblerflavio/finance_control_public.git
cd finance_control_public
./start.sh          # then open http://localhost:8000
```

The first start sets up a Python environment and installs the frontend packages, which takes a minute or two.
Stop the app with `Ctrl+C`. Start it again with `./start.sh`.

To update later: `git pull`, then `./start.sh`. Your data is not touched by updates.

## Get your data

### SGKB bank account

In the SGKB e-banking, open your account, choose the period you want and export the transactions as **CSV**.
The file is called `Kontoauszug_….csv`. The bank export is up to date to the day.

### SGKB Visa card (Viseca)

Log in at [one.viseca.ch](https://one.viseca.ch), open the transactions and export them as **CSV**
(`Transactions_….csv`). Choose **"Transaktionen der letzten 2 Jahre"** for the first import.
The card export only contains transactions of closed statements, so the newest card purchases show up
after your next card statement. The sidebar shows how up to date each account is.

### Any other bank or card

Export the transactions as **CSV** from your e-banking or card portal and drop the file on the Import page.
The first time, the app shows the file and asks which column is the date, the amount (one column, or
money out and money in separately) and the booking text, plus the date and number style. It guesses most of it,
and shows how the transactions will look before you save. The format is then remembered and the next export
from the same bank is recognised by its column names. Saved formats are listed on the Import page.

Good to know:
- If the file has no currency column, choose the account's currency in the setup. Other currencies than
  your main currency are converted (see [Currencies](#currencies)).
- If the file has a transaction ID column, choose it: that's the safest way to skip duplicates.
- If you pay your card bill from your bank account, give that payment the category *Credit Card Bill*
  on both sides, so purchases aren't counted twice.

### Import

Drop the CSV files on the **Import** page. You can import overlapping periods as often as you like:
transactions that are already there are skipped.
Import at least 6–12 months, so recurring costs can be detected.

> Keep the exported CSV files private. They contain your IBAN and your name.
> Delete them after the import if you don't need them anymore.

## First steps

1. **Transactions:** most merchants get a category automatically. Give the rest a category.
   With *"apply to all of this merchant"* turned on, a rule is created that also applies to future imports.
2. **Salary:** bookings with "Lohn", "Salär" or "Gehalt" count as salary. If your salary shows up
   as *Other Income*, set it to *Salary* once with *"apply to all"*. Some pages use your payday.
3. **Categories & rules:** add your own categories and rules (text or regular expression).
   Your rules always win over the built-in ones.
4. **Recurring costs:** mark the detected subscriptions and bills as *known*, or as *false positive*.

## Pages

| Page | What it shows |
|---|---|
| **Overview** | Week, month or year: income, spending, savings rate, spending by category, top merchants. Weeks run Monday to Sunday |
| **Compare months** | A month against your other months: a running month is compared on the same days (e.g. the 1st–20th), against the typical month (median of the 12 before), last month and a year ago; per category, with an estimate for the whole month |
| **Transactions** | Search, filter and recategorise transactions, also many at once |
| **Recurring costs** | Subscriptions and bills with their monthly and yearly cost, price increases, cancelled ones |
| **Eating out** | Restaurants and takeaway, alone vs. with friends, money friends paid back via TWINT, an optional monthly limit |
| **Savings** | Money moved to savings accounts, pillar 3a and HäschCash, and what you took back out (e.g. for taxes) |
| **Spending patterns** | Weekdays vs. weekend, spending around payday, a calendar heatmap, small purchases |
| **Categories & rules** | Your categories, their kind, and the rules that assign them |
| **Import** | Upload CSV exports |

## How amounts are counted

Each category has a *kind*:

| kind | counted as | examples |
|---|---|---|
| expense | spending | Groceries, Subscriptions |
| income | income | Salary, TWINT from people |
| savings | put aside, not spending | HäschCash round-ups, pillar 3a |
| transfer | ignored | Viseca card bill, transfers between your own accounts |

The card bill is a *transfer*, so card purchases aren't counted twice
(once on the card and once as the bill on the bank account).

## Currencies

All amounts are shown in one **main currency**: CHF by default, or EUR, USD or GBP.
Switch it on the Import page; you can switch back and forth at any time.

- Transactions in another currency (e.g. a EUR account, set in the CSV setup) are converted with the
  official **daily rate of the European Central Bank** for their day. On weekends and holidays the last
  working day's rate is used. The original amount stays visible on the Transactions page.
- The rates come from [frankfurter.dev](https://frankfurter.dev) (free, based on the ECB). Only the currencies and
  dates are sent, never amounts or anything else. Each period is downloaded once and then stored,
  so it works offline afterwards. With everything in your main currency, nothing is downloaded at all.
- Without internet, the import still works: those transactions are shown unconverted and marked
  until you click *Download exchange rates* on the Import page.
- Switching the main currency recalculates every amount from the original ones, so switching back gives exactly
  the same numbers again. Limits you entered (e.g. for eating out) keep their number and are read in the new currency.

## Your data

- Everything lives in `backend/data/finance.db`. **Back up this file** if you don't want to lose your categories and decisions.
- To start over, stop the app and delete that file.
- The file and all `*.csv` files are git-ignored, so they never end up in a commit.

## For developers

```
backend/   FastAPI + SQLite (Python)
  app/parsers.py     SGKB / Viseca CSV parsing
  app/csvmap.py      any other CSV: column mapping, saved formats
  app/fx.py          main currency, daily exchange rates
  app/normalize.py   merchant name cleanup
  app/defaults.py    default categories, rules, merchant aliases
  app/recurring.py   recurring payment detection
  app/analytics.py   weekly / monthly / yearly summaries
  app/compare.py     month comparison
frontend/  React + Vite + Recharts
```

- Development with hot reload: `./start.sh --dev`, then open http://localhost:5173
- Tests: `cd backend && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/pytest`
- The test files in `backend/tests/fixtures` contain made-up data only. Never add real exports.

## License

[MIT](LICENSE)
