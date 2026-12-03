import { useEffect, useMemo, useState } from "react";
import { api, Category, Transaction } from "../api";
import { day, lastWeek, money, monthLabel, periodLabel, weekLabel, cur } from "../format";
import { navigate } from "../App";

export function CategorySelect({
  categories,
  value,
  onChange,
  className = "cat",
}: {
  categories: Category[];
  value: number | null;
  onChange: (id: number | null) => void;
  className?: string;
}) {
  const groups: [string, Category[]][] = [
    ["Spending", categories.filter((c) => c.kind === "expense")],
    ["Income", categories.filter((c) => c.kind === "income")],
    ["Savings", categories.filter((c) => c.kind === "savings")],
    ["Not counted (transfers)", categories.filter((c) => c.kind === "transfer")],
  ];
  return (
    <select
      className={`${className} ${value == null ? "empty" : ""}`}
      value={value ?? ""}
      onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}
      onClick={(e) => e.stopPropagation()}
    >
      <option value="">— Uncategorized —</option>
      {groups.map(([label, cats]) => (
        <optgroup key={label} label={label}>
          {cats.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </optgroup>
      ))}
    </select>
  );
}

export default function Transactions({ params }: { params: URLSearchParams }) {
  const [months, setMonths] = useState<string[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [rows, setRows] = useState<Transaction[] | null>(null);
  const [search, setSearch] = useState(params.get("q") ?? "");
  const [remember, setRemember] = useState(false);
  const [flash, setFlash] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [bulkCat, setBulkCat] = useState<number | null>(null);

  const month = params.get("month") ?? "";
  const prevWeek = lastWeek(); // Monday to Sunday
  const category = params.get("category");
  const uncategorized = params.get("uncategorized") === "1";
  const merchant = params.get("merchant") ?? "";
  const q = params.get("q") ?? "";

  const setFilter = (patch: Record<string, string | null | undefined>) => {
    const next: Record<string, string | null | undefined> = { month, category, uncategorized: uncategorized ? "1" : null, merchant, q, ...patch };
    navigate("transactions", next);
  };

  useEffect(() => {
    api.months().then(setMonths);
    api.categories().then(setCategories);
  }, []);

  const load = () =>
    api
      .transactions({
        month: month || undefined,
        category_id: category ? Number(category) : undefined,
        uncategorized,
        merchant: merchant || undefined,
        q: q || undefined,
      })
      .then(setRows);

  useEffect(() => {
    setSelected(new Set());
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [month, category, uncategorized, merchant, q]);

  const toggle = (id: number) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const allSelected = !!rows?.length && rows.every((t) => selected.has(t.id));
  const toggleAll = () => setSelected(allSelected ? new Set() : new Set((rows ?? []).map((t) => t.id)));
  const selectedSum = (rows ?? []).filter((t) => selected.has(t.id)).reduce((s, t) => s + t.amount, 0);

  async function applyBulk() {
    const ids = [...selected];
    const res = await api.bulkCategory(ids, bulkCat);
    const name = bulkCat == null ? "rules (uncategorized unless a rule matches)" : categories.find((c) => c.id === bulkCat)?.name;
    setFlash(`${res.updated} transaction(s) set to ${name}. Only these were changed, no rule was created.`);
    setSelected(new Set());
    load();
  }

  // debounce the search box into the URL
  useEffect(() => {
    if (search === q) return;
    const t = setTimeout(() => setFilter({ q: search }), 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);

  const totals = useMemo(() => {
    const r = rows ?? [];
    return {
      out: r.filter((t) => t.amount < 0 && t.category_kind !== "transfer").reduce((s, t) => s - t.amount, 0),
      in: r.filter((t) => t.amount > 0 && t.category_kind !== "transfer").reduce((s, t) => s + t.amount, 0),
    };
  }, [rows]);

  async function changeCategory(tx: Transaction, categoryId: number | null) {
    const res = await api.updateTransaction(tx.id, { category_id: categoryId, remember: remember && categoryId != null });
    if (remember && categoryId != null) {
      const name = categories.find((c) => c.id === categoryId)?.name;
      setFlash(`Rule saved: "${tx.merchant}" → ${name}. ${res.recategorized} transaction(s) updated.`);
    }
    load();
  }

  const catName = category ? categories.find((c) => String(c.id) === category)?.name : null;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Transactions</h1>
          <p>
            {[month && periodLabel(month), uncategorized ? "uncategorized" : catName, merchant && `“${merchant}”`].filter(Boolean).join(" · ") ||
              "All accounts and months"}
          </p>
        </div>
      </div>

      <div className="toolbar">
        <select value={month} onChange={(e) => setFilter({ month: e.target.value })} aria-label="Month">
          <option value="">All months</option>
          <option value={prevWeek}>Last week ({weekLabel(prevWeek).split(" · ")[1]})</option>
          {month.includes("-W") && month !== prevWeek && <option value={month}>{periodLabel(month)}</option>}
          {[...new Set(months.map((m) => m.slice(0, 4)))].map((y) => (
            <option key={y} value={y}>
              Whole year {y}
            </option>
          ))}
          {months.map((m) => (
            <option key={m} value={m}>
              {monthLabel(m)}
            </option>
          ))}
        </select>
        <select
          value={uncategorized ? "none" : (category ?? "")}
          onChange={(e) =>
            e.target.value === "none" ? setFilter({ uncategorized: "1", category: null }) : setFilter({ category: e.target.value, uncategorized: null })
          }
          aria-label="Category"
        >
          <option value="">All categories</option>
          <option value="none">Uncategorized only</option>
          {categories.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        <input type="search" placeholder="Search merchant or text…" value={search} onChange={(e) => setSearch(e.target.value)} style={{ minWidth: 220 }} />
        {merchant && (
          <button className="btn small" onClick={() => setFilter({ merchant: null })}>
            {merchant} ✕
          </button>
        )}
        <label className="check" title="When you pick a category, create a rule so every past and future transaction of this merchant gets it too">
          <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
          Apply category to all of this merchant
        </label>
      </div>

      {flash && (
        <div className="notice" onClick={() => setFlash(null)}>
          {flash}
        </div>
      )}

      <section className="card">
        {rows === null ? null : rows.length === 0 ? (
          <div className="empty">No transactions match.</div>
        ) : (
          <>
            <div className="card-head">
              <span className="sub">
                {rows.length} transactions · out {money(totals.out)} · in {money(totals.in)} (transfers excluded)
              </span>
            </div>
            {selected.size > 0 && (
              <div className="bulk-bar">
                <b>{selected.size} selected</b>
                <span className="dim">sum {money(selectedSum)}</span>
                <span>Set category to</span>
                <CategorySelect categories={categories} value={bulkCat} onChange={setBulkCat} />
                <button className="btn small primary" onClick={applyBulk} disabled={bulkCat == null} title={bulkCat == null ? "Pick a category first" : undefined}>
                  Apply to selected
                </button>
                <button className="btn small" onClick={() => setSelected(new Set())}>
                  Clear selection
                </button>
              </div>
            )}
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th style={{ width: 28 }}>
                      <input type="checkbox" checked={allSelected} onChange={toggleAll} aria-label="Select all shown" title="Select all shown" />
                    </th>
                    <th>Date</th>
                    <th>Merchant</th>
                    <th>Account</th>
                    <th>Category</th>
                    <th className="num">{cur()}</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((t) => (
                    <tr key={t.id} className={`${t.category_kind === "transfer" ? "faded" : ""} ${selected.has(t.id) ? "selected" : ""}`}>
                      <td>
                        <input type="checkbox" checked={selected.has(t.id)} onChange={() => toggle(t.id)} aria-label="Select" />
                      </td>
                      <td className="dim" style={{ whiteSpace: "nowrap" }}>
                        {day(t.date)}
                      </td>
                      <td>
                        <a
                          href={`#/transactions?merchant=${encodeURIComponent(t.merchant)}`}
                          style={{ color: "inherit", textDecoration: "none" }}
                          title="Show all transactions of this merchant"
                        >
                          {t.merchant}
                        </a>
                        <div className="raw" title={t.raw_text}>
                          {t.raw_text}
                        </div>
                      </td>
                      <td className="dim">{t.account}</td>
                      <td>
                        <CategorySelect categories={categories} value={t.category_id} onChange={(id) => changeCategory(t, id)} />
                        {t.category_source === "manual" && (
                          <span className="dim" title="Set by hand; rules won't change it">
                            {" "}
                            ✎
                          </span>
                        )}
                      </td>
                      <td className={`num ${t.amount > 0 ? "pos" : ""}`}>
                        {t.amount > 0 ? "+" : ""}
                        {money(t.amount)}
                        {t.fx_pending ? (
                          <div className="error" title="No exchange rate yet: shown unconverted. Update the rates on the Import page.">
                            {t.account_currency}, not converted
                          </div>
                        ) : t.account_currency !== cur() && t.account_amount != null ? (
                          <div className="dim">
                            {t.account_currency} {money(Math.abs(t.account_amount))}
                          </div>
                        ) : (
                          t.orig_currency &&
                          t.orig_currency !== t.account_currency &&
                          t.orig_amount != null && (
                            <div className="dim">
                              {t.orig_currency} {money(Math.abs(t.orig_amount))}
                            </div>
                          )
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>
    </>
  );
}
