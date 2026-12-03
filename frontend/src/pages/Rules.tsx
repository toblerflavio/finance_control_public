import { useEffect, useState } from "react";
import { api, Category, CategoryKind, Rule } from "../api";
import { CategorySelect } from "./Transactions";
import { cur, money } from "../format";

const KIND_LABEL: Record<CategoryKind, string> = {
  expense: "Spending",
  income: "Income",
  savings: "Savings (not spending)",
  transfer: "Transfer (ignored)",
};

const MATCH_LABEL: Record<Rule["match_type"], string> = {
  contains: "text contains",
  regex: "regex",
  merchant: "merchant is",
};

export default function Rules() {
  const [categories, setCategories] = useState<Category[]>([]);
  const [rules, setRules] = useState<Rule[]>([]);
  const [showDefaults, setShowDefaults] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const [draft, setDraft] = useState<{ pattern: string; match_type: Rule["match_type"]; category_id: number | null; min: string; max: string }>({
    pattern: "",
    match_type: "contains",
    category_id: null,
    min: "",
    max: "",
  });
  // amount typed by you -> cents; empty = no limit
  const toCents = (v: string) => (v.trim() === "" ? null : Math.round(parseFloat(v) * 100));
  const draftRule = () => ({
    pattern: draft.pattern,
    match_type: draft.match_type,
    category_id: draft.category_id ?? 0,
    priority: 0,
    amount_min_cents: toCents(draft.min),
    amount_max_cents: toCents(draft.max),
  });
  const [preview, setPreview] = useState<{ matches: number; merchants: string[] } | null>(null);
  const [newCat, setNewCat] = useState<{ name: string; kind: CategoryKind }>({ name: "", kind: "expense" });

  const load = () => {
    api.categories().then(setCategories);
    api.rules().then(setRules);
  };
  useEffect(load, []);

  useEffect(() => {
    setPreview(null);
    if (!draft.pattern.trim()) return;
    const t = setTimeout(
      () =>
        api
          .previewRule(draftRule())
          .then((p) => {
            setPreview(p);
            setErr(null);
          })
          .catch((e) => setErr(String(e.message ?? e))),
      300,
    );
    return () => clearTimeout(t);
  }, [draft.pattern, draft.match_type, draft.min, draft.max]);

  async function addRule() {
    if (!draft.pattern.trim() || draft.category_id == null) return;
    try {
      const r = await api.createRule(draftRule());
      setMsg(`Rule added — ${r.recategorized} transaction(s) changed category.`);
      setDraft({ ...draft, pattern: "", min: "", max: "" });
      load();
    } catch (e) {
      setErr(String((e as Error).message));
    }
  }

  async function deleteRule(r: Rule) {
    const res = await api.deleteRule(r.id);
    setMsg(`Rule removed — ${res.recategorized} transaction(s) changed category.`);
    load();
  }

  async function addCategory() {
    if (!newCat.name.trim()) return;
    try {
      await api.createCategory(newCat.name, newCat.kind);
      setNewCat({ name: "", kind: newCat.kind });
      load();
    } catch (e) {
      setErr(String((e as Error).message));
    }
  }

  async function changeKind(c: Category, kind: CategoryKind) {
    await api.updateCategory(c.id, c.name, kind);
    load();
  }

  async function renameCategory(c: Category) {
    const name = prompt("New name", c.name);
    if (name && name.trim() && name !== c.name) {
      await api.updateCategory(c.id, name, c.kind);
      load();
    }
  }

  async function deleteCategory(c: Category) {
    if (!confirm(`Delete "${c.name}"? Its ${c.tx_count} transactions become uncategorized, and its rules are removed.`)) return;
    await api.deleteCategory(c.id);
    load();
  }

  const userRules = rules.filter((r) => r.source === "user");
  const defaultRules = rules.filter((r) => r.source === "default");

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Categories & rules</h1>
          <p>Rules assign categories automatically on every import. Your rules always win over the built-in ones.</p>
        </div>
      </div>
      {msg && (
        <div className="notice" onClick={() => setMsg(null)}>
          {msg}
        </div>
      )}
      {err && <div className="notice warn">{err}</div>}

      <div className="grid">
        <section className="card">
          <div className="card-head">
            <h2>Rules</h2>
            <span className="sub">matched against merchant name + original booking text, case-insensitive; optional amount limits ignore the sign</span>
          </div>
          <div className="toolbar">
            <select value={draft.match_type} onChange={(e) => setDraft({ ...draft, match_type: e.target.value as Rule["match_type"] })}>
              <option value="contains">text contains</option>
              <option value="merchant">merchant is exactly</option>
              <option value="regex">regex</option>
            </select>
            <input
              type="text"
              placeholder={draft.match_type === "regex" ? "e.g. netflix|spotify" : "e.g. Bäckerei Muster"}
              value={draft.pattern}
              onChange={(e) => setDraft({ ...draft, pattern: e.target.value })}
              onKeyDown={(e) => e.key === "Enter" && addRule()}
            />
            <input
              type="number"
              min="0"
              step="0.05"
              placeholder={`from ${cur()}`}
              title="Only amounts of at least this size (optional)"
              style={{ width: 90 }}
              value={draft.min}
              onChange={(e) => setDraft({ ...draft, min: e.target.value })}
            />
            <input
              type="number"
              min="0"
              step="0.05"
              placeholder={`below ${cur()}`}
              title="Only amounts smaller than this (optional)"
              style={{ width: 90 }}
              value={draft.max}
              onChange={(e) => setDraft({ ...draft, max: e.target.value })}
            />
            <span className="dim">→</span>
            <CategorySelect categories={categories} value={draft.category_id} onChange={(id) => setDraft({ ...draft, category_id: id })} className="" />
            <button className="btn primary" disabled={!draft.pattern.trim() || draft.category_id == null} onClick={addRule}>
              Add rule
            </button>
          </div>
          {preview && (
            <div className="dim" style={{ marginBottom: 12 }}>
              Matches {preview.matches} transaction(s){preview.merchants.length > 0 && `: ${preview.merchants.join(", ")}`}
            </div>
          )}

          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>When</th>
                  <th>Category</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {userRules.length === 0 && (
                  <tr>
                    <td colSpan={3} className="dim">
                      No rules of your own yet. Picking a category on the Transactions page creates one.
                    </td>
                  </tr>
                )}
                {userRules.map((r) => (
                  <RuleRow key={r.id} r={r} onDelete={() => deleteRule(r)} />
                ))}
                <tr>
                  <td colSpan={3}>
                    <button className="btn small" onClick={() => setShowDefaults(!showDefaults)}>
                      {showDefaults ? "Hide" : "Show"} {defaultRules.length} built-in rules
                    </button>
                  </td>
                </tr>
                {showDefaults && defaultRules.map((r) => <RuleRow key={r.id} r={r} onDelete={() => deleteRule(r)} />)}
              </tbody>
            </table>
          </div>
        </section>

        <section className="card">
          <div className="card-head">
            <h2>Categories</h2>
          </div>
          <div className="toolbar">
            <input type="text" placeholder="New category" value={newCat.name} onChange={(e) => setNewCat({ ...newCat, name: e.target.value })} onKeyDown={(e) => e.key === "Enter" && addCategory()} />
            <select value={newCat.kind} onChange={(e) => setNewCat({ ...newCat, kind: e.target.value as CategoryKind })}>
              {Object.entries(KIND_LABEL).map(([k, l]) => (
                <option key={k} value={k}>
                  {l}
                </option>
              ))}
            </select>
            <button className="btn primary" onClick={addCategory} disabled={!newCat.name.trim()}>
              Add
            </button>
          </div>
          <div className="table-wrap">
            <table>
              <tbody>
                {categories.map((c) => (
                  <tr key={c.id}>
                    <td>
                      <a href={`#/transactions?category=${c.id}`} style={{ color: "inherit" }}>
                        {c.name}
                      </a>
                      <div className="dim">{c.tx_count} transactions</div>
                    </td>
                    <td>
                      <select className="cat" value={c.kind} onChange={(e) => changeKind(c, e.target.value as CategoryKind)} title="How this category counts in totals">
                        {Object.entries(KIND_LABEL).map(([k, l]) => (
                          <option key={k} value={k}>
                            {l}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td className="num">
                      <button className="btn small" onClick={() => renameCategory(c)}>
                        Rename
                      </button>{" "}
                      <button className="btn small danger" onClick={() => deleteCategory(c)}>
                        Delete
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </>
  );
}

function RuleRow({ r, onDelete }: { r: Rule; onDelete: () => void }) {
  return (
    <tr>
      <td>
        <span className="dim">{MATCH_LABEL[r.match_type]}</span> <code>{r.pattern}</code>
        {amountLimit(r) && <span className="dim"> · {amountLimit(r)}</span>}
      </td>
      <td>{r.category}</td>
      <td className="num">
        <button className="btn small danger" onClick={onDelete}>
          Delete
        </button>
      </td>
    </tr>
  );
}

function amountLimit(r: Rule): string | null {
  const amt = (c: number) => `${cur()} ${money(c / 100)}`;
  if (r.amount_min_cents != null && r.amount_max_cents != null) return `from ${amt(r.amount_min_cents)} to below ${amt(r.amount_max_cents)}`;
  if (r.amount_min_cents != null) return `from ${amt(r.amount_min_cents)}`;
  if (r.amount_max_cents != null) return `below ${amt(r.amount_max_cents)}`;
  return null;
}
