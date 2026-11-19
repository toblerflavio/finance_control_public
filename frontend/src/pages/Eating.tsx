import { useEffect, useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, Category, Company, EatingOverview, Meal } from "../api";
import { compact, day, money, money0, monthLabel, monthShortLabel, cur } from "../format";
import { navigate } from "../App";
import { CategorySelect } from "./Transactions";

type Filter = "all" | "alone" | "friends" | "untagged" | "repay";

const FILTERS: [Filter, string][] = [
  ["all", "All"],
  ["untagged", "Not tagged"],
  ["alone", "Alone"],
  ["friends", "With friends"],
  ["repay", "Possible repayments"],
];

export default function EatingPage({ params }: { params: URLSearchParams }) {
  const [o, setO] = useState<EatingOverview | null>(null);
  const [categories, setCategories] = useState<Category[]>([]);
  const [filter, setFilter] = useState<Filter>("all");
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const year = params.get("year") ? Number(params.get("year")) : undefined;
  const month = params.get("month") ?? ""; // "" = whole year
  const setMonth = (m: string) => navigate("eating", { year: o?.year ?? year, month: m || undefined });

  const load = () => api.eating(year).then(setO);
  useEffect(() => {
    load();
    setSelected(new Set());
  }, [year]);
  useEffect(() => {
    api.categories().then(setCategories);
  }, []);

  const meals = useMemo(() => {
    const list = (o?.meals ?? []).filter((m) => !month || m.date.startsWith(month));
    const f: Record<Filter, (m: Meal) => boolean> = {
      all: () => true,
      alone: (m) => m.company === "alone",
      friends: (m) => m.company === "friends",
      untagged: (m) => m.company === null,
      repay: (m) => m.candidates.length > 0,
    };
    return list.filter(f[filter]).slice().reverse();
  }, [o, month, filter]);

  if (!o) return null;
  if (o.category_id == null)
    return (
      <div className="card empty">
        There is no category called "{o.category}". Create it (or rename yours) on <a href="#/rules">Categories & rules</a>.
      </div>
    );

  if (o.year == null || o.meals.length === 0)
    return (
      <>
        <div className="page-head">
          <div>
            <h1>Eating out</h1>
            <p>Restaurants and takeaway, alone or with friends, minus what friends paid back.</p>
          </div>
        </div>
        <div className="card empty">
          No payments in “{o.category}” yet. <a href="#/import">Import your exports</a>, or give restaurant payments that
          category on <a href="#/transactions">Transactions</a>.
        </div>
      </>
    );

  async function run(fn: () => Promise<unknown>) {
    setBusy(true);
    try {
      await fn();
      await load();
    } finally {
      setBusy(false);
    }
  }

  const tag = (ids: number[], company: Company | null) =>
    run(async () => {
      await api.setMealCompany(ids, company);
      setSelected(new Set());
    });

  const untagged = o.meals.filter((m) => m.company === null);
  const applySuggestions = () =>
    run(async () => {
      const alone = untagged.filter((m) => m.suggested === "alone").map((m) => m.id);
      const friends = untagged.filter((m) => m.suggested === "friends").map((m) => m.id);
      if (alone.length) await api.setMealCompany(alone, "alone");
      if (friends.length) await api.setMealCompany(friends, "friends");
    });

  const allSel = meals.length > 0 && meals.every((m) => selected.has(m.id));

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Eating out</h1>
          <p>
            Restaurants and takeaway, alone or with friends, minus what friends paid back.
            {o.data_until && <> Data up to {day(o.data_until)}.</>}
          </p>
        </div>
        <div className="toolbar" style={{ margin: 0 }}>
          <div className="seg" role="group" aria-label="Year">
            {o.years.map((y) => (
              <button key={y} className={`btn small ${o.year === y ? "on" : ""}`} onClick={() => navigate("eating", { year: y })}>
                {y}
              </button>
            ))}
          </div>
          <select value={month} onChange={(e) => setMonth(e.target.value)} aria-label="Month">
            <option value="">Whole year {o.year}</option>
            {o.months
              .slice()
              .reverse()
              .map((m) => (
                <option key={m.month} value={m.month}>
                  {monthLabel(m.month)}
                </option>
              ))}
          </select>
        </div>
      </div>

      {untagged.length > 0 && (
        <div className="notice warn">
          <b>{untagged.length}</b> meals in {o.year} aren't tagged yet. Suggestion: {untagged.filter((m) => m.suggested === "alone").length} alone,{" "}
          {untagged.filter((m) => m.suggested === "friends").length} with friends (when friends paid back or the bill was much bigger than usual).{" "}
          <button className="btn small primary" disabled={busy} onClick={applySuggestions}>
            Apply suggestions
          </button>{" "}
          <span className="dim">you can still change each one below</span>
        </div>
      )}

      <Goals o={o} month={month} onChanged={load} />
      <MonthChart o={o} />
      <MonthTable o={o} onPick={(m) => setMonth(m === month ? "" : m)} picked={month} />

      <section className="card">
        <div className="card-head">
          <div>
            <h2>Meals {month ? monthLabel(month) : o.year}</h2>
            <span className="sub">
              {meals.length} shown · {money(meals.reduce((s, m) => s + m.net, 0))} net
            </span>
          </div>
        </div>
        <div className="toolbar">
          <div className="seg" role="group" aria-label="Filter">
            {FILTERS.map(([f, label]) => (
              <button key={f} className={`btn small ${filter === f ? "on" : ""}`} onClick={() => setFilter(f)}>
                {label}
              </button>
            ))}
          </div>
        </div>

        {selected.size > 0 && (
          <div className="bulk-bar">
            <b>{selected.size} selected</b>
            <button className="btn small" disabled={busy} onClick={() => tag([...selected], "alone")}>
              Alone
            </button>
            <button className="btn small" disabled={busy} onClick={() => tag([...selected], "friends")}>
              With friends
            </button>
            <button className="btn small" disabled={busy} onClick={() => tag([...selected], null)}>
              Remove tag
            </button>
            <NotAMeal categories={categories} eatingId={o.category_id} busy={busy} onMove={(cat) => run(() => api.bulkCategory([...selected], cat).then(() => setSelected(new Set())))} />
            <button className="btn small" onClick={() => setSelected(new Set())}>
              Clear selection
            </button>
          </div>
        )}

        {meals.length === 0 ? (
          <div className="empty">Nothing here.</div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th style={{ width: 28 }}>
                    <input
                      type="checkbox"
                      checked={allSel}
                      onChange={() => setSelected(allSel ? new Set() : new Set(meals.map((m) => m.id)))}
                      aria-label="Select all shown"
                    />
                  </th>
                  <th>Date</th>
                  <th>Where</th>
                  <th>Who</th>
                  <th>Paid back by friends</th>
                  <th className="num">Paid</th>
                  <th className="num">Net</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {meals.map((m) => (
                  <MealRow
                    key={m.id}
                    m={m}
                    busy={busy}
                    checked={selected.has(m.id)}
                    onCheck={() =>
                      setSelected((prev) => {
                        const next = new Set(prev);
                        if (next.has(m.id)) next.delete(m.id);
                        else next.add(m.id);
                        return next;
                      })
                    }
                    onTag={(c) => tag([m.id], c)}
                    onLink={(rid) => run(() => api.linkRepayment(m.id, rid))}
                    onUnlink={(rid) => run(() => api.unlinkRepayment(rid))}
                    notAMeal={
                      <NotAMeal compact categories={categories} eatingId={o.category_id} busy={busy} onMove={(cat) => run(() => api.bulkCategory([m.id], cat))} />
                    }
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}

function MealRow({
  m,
  busy,
  checked,
  onCheck,
  onTag,
  onLink,
  onUnlink,
  notAMeal,
}: {
  notAMeal: React.ReactNode;
  m: Meal;
  busy: boolean;
  checked: boolean;
  onCheck: () => void;
  onTag: (c: Company | null) => void;
  onLink: (repaymentId: number) => void;
  onUnlink: (repaymentId: number) => void;
}) {
  const tagBtn = (c: Company, label: string) => {
    const on = m.company === c;
    const hint = m.company === null && m.suggested === c;
    return (
      <button
        className={`btn small ${on ? "on" : ""} ${hint ? "hint" : ""}`}
        disabled={busy}
        onClick={() => onTag(on ? null : c)}
        title={hint ? "Suggested" : on ? "Click again to remove the tag" : undefined}
      >
        {label}
      </button>
    );
  };
  return (
    <tr className={checked ? "selected" : ""}>
      <td>
        <input type="checkbox" checked={checked} onChange={onCheck} aria-label="Select" />
      </td>
      <td className="dim" style={{ whiteSpace: "nowrap" }}>
        {day(m.date)}
      </td>
      <td>
        {m.merchant}
      </td>
      <td style={{ whiteSpace: "nowrap" }}>
        <span className="seg">
          {tagBtn("alone", "Alone")}
          {tagBtn("friends", "Friends")}
        </span>
      </td>
      <td>
        {m.repayments.map((r) => (
          <span key={r.id} className="pill good">
            {r.merchant.replace(/^TWINT from /, "")} {money(r.amount)}{" "}
            <button className="link-btn" disabled={busy} onClick={() => onUnlink(r.id)} title="Unlink: count it as income again">
              ✕
            </button>
          </span>
        ))}
        {m.candidates.map((c) => (
          <button
            key={c.id}
            className="btn small dashed"
            disabled={busy}
            onClick={() => onLink(c.id)}
            title={`${c.merchant} on ${day(c.date)}: link it to this meal (it then lowers eating-out spending instead of counting as income)`}
          >
            + {c.merchant.replace(/^TWINT from /, "")} {money(c.amount)} ({day(c.date).slice(0, 5)})
          </button>
        ))}
      </td>
      <td className="num">{money(m.amount)}</td>
      <td className="num">
        <b>{money(m.net)}</b>
      </td>
      <td>{notAMeal}</td>
    </tr>
  );
}

/** "Not a meal": moves the payment to another category, so it leaves this page (e.g. a parking fee at a restaurant). */
function NotAMeal({
  categories,
  eatingId,
  busy,
  onMove,
  compact = false,
}: {
  categories: Category[];
  eatingId: number | null;
  busy: boolean;
  onMove: (categoryId: number) => void;
  compact?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const fallback = categories.find((c) => c.name === "Other Expenses")?.id ?? null;
  const [target, setTarget] = useState<number | null>(null);
  const choice = target ?? fallback;
  if (!open)
    return (
      <button className={compact ? "link-btn dim" : "btn small"} onClick={() => setOpen(true)} title="Not a meal: move it to another category">
        {compact ? "not a meal" : "Not a meal…"}
      </button>
    );
  return (
    <span className="toolbar" style={{ margin: 0, gap: 4, justifyContent: "flex-end" }}>
      <CategorySelect categories={categories.filter((c) => c.id !== eatingId)} value={choice} onChange={setTarget} />
      <button className="btn small primary" disabled={busy || choice == null} onClick={() => choice != null && onMove(choice)}>
        Move
      </button>
      <button className="btn small" onClick={() => setOpen(false)}>
        ✕
      </button>
    </span>
  );
}

function shiftMonth(m: string, d: number) {
  const [y, mo] = m.split("-").map(Number);
  const i = y * 12 + mo - 1 + d;
  return `${Math.floor(i / 12)}-${String((i % 12) + 1).padStart(2, "0")}`;
}

function Goals({ o, month, onChanged }: { o: EatingOverview; month: string; onChanged: () => void }) {
  const until = o.data_until ?? "";
  const isMonth = month !== "";
  const label = isMonth ? monthLabel(month) : String(o.year);
  // the selected period, cut at the newest data
  const start = isMonth ? `${month}-01` : `${o.year}-01-01`;
  const endExcl = isMonth ? `${shiftMonth(month, 1)}-01` : `${(o.year ?? 0) + 1}-01-01`;
  const last = until && until < endExcl ? until : daysBefore(endExcl);

  const meals = o.meals.filter((m) => m.date >= start && m.date <= last);
  const net = (l: Meal[]) => l.reduce((s, m) => s + m.net, 0);
  const alone = meals.filter((m) => m.company === "alone");
  const friends = meals.filter((m) => m.company === "friends");
  const untagged = meals.filter((m) => m.company === null);
  const nMonths = isMonth ? 1 : o.months.length;
  const limit = o.alone_limit != null ? o.alone_limit * nMonths : null;
  const aloneNet = net(alone);
  const pct = limit ? Math.min(100, (aloneNet / limit) * 100) : 0;
  const over = limit != null && aloneNet > limit;

  const [editing, setEditing] = useState(false);
  const [limitInput, setLimitInput] = useState(o.alone_limit != null ? String(o.alone_limit) : "");
  async function saveLimit() {
    await api.setAloneLimit(limitInput.trim() === "" ? null : Number(limitInput));
    setEditing(false);
    onChanged();
  }

  return (
    <div className="tiles">
      <div className="tile">
        <div className="label">Eating out alone in {label}</div>
        <div className={`value ${over ? "up-bad" : ""}`}>
          {money0(aloneNet)}
          <small>{limit != null ? `of ${money0(limit)} ${cur()}` : cur()}</small>
        </div>
        {limit != null && (
          <div className="meter" role="img" aria-label={`${pct.toFixed(0)}% of the limit used`}>
            <div className={over ? "over" : ""} style={{ width: `${pct}%` }} />
          </div>
        )}
        <div className="delta">
          {editing ? (
            <span className="toolbar" style={{ margin: 0 }}>
              <input
                type="number"
                min={0}
                step={10}
                value={limitInput}
                onChange={(e) => setLimitInput(e.target.value)}
                placeholder={`${cur()} per month`}
                style={{ width: 120 }}
                autoFocus
              />
              <button className="btn small primary" onClick={saveLimit}>
                Save
              </button>
            </span>
          ) : (
            <>
              {alone.length} meals{untagged.length > 0 && <> · {untagged.length} not tagged</>} ·{" "}
              <button className="link-btn" onClick={() => setEditing(true)}>
                {o.alone_limit != null ? `limit ${money0(o.alone_limit)} / month` : "set a monthly limit"}
              </button>
            </>
          )}
        </div>
      </div>
      <div className="tile">
        <div className="label">Eating out {label} (net)</div>
        <div className="value">
          {money0(net(meals))}
          <small>{cur()} · {meals.length} meals</small>
        </div>
        <div className="delta">
          alone {money0(aloneNet)} · friends {money0(net(friends))}
          {untagged.length > 0 && <> · not tagged {money0(net(untagged))}</>}
          {meals.some((m) => m.repaid > 0) && <> · paid back {money0(meals.reduce((s, m) => s + m.repaid, 0))}</>}
        </div>
      </div>
    </div>
  );
}

function daysBefore(iso: string) {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - 1);
  return d.toISOString().slice(0, 10);
}

type Row = EatingOverview["months"][number];

function ChartTip({ active, payload, label }: { active?: boolean; label?: string; payload?: { payload: Row }[] }) {
  if (!active || !label || !payload?.length) return null;
  const r = payload[0].payload;
  const line = (color: string, name: string, v: { n: number; net: number }) => (
    <div className="row">
      <span>
        <i className="swatch" style={{ background: color }} /> {name} ({v.n}×)
      </span>
      <b>{money(v.net)}</b>
    </div>
  );
  return (
    <div className="chart-tooltip">
      <div className="t">{monthLabel(label)}</div>
      {line("var(--series-2)", "Alone", r.alone)}
      {line("var(--series-1)", "With friends", r.friends)}
      {r.untagged.n > 0 && line("var(--axis)", "Not tagged", r.untagged)}
    </div>
  );
}

function MonthChart({ o }: { o: EatingOverview }) {
  const data = o.months.map((m) => ({ ...m, a: m.alone.net, f: m.friends.net, u: m.untagged.net }));
  const axis = { tick: { fill: "var(--muted)", fontSize: 12 }, tickLine: false, axisLine: { stroke: "var(--axis)" } };
  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2>Per month {o.year}</h2>
          <span className="sub">net, after what friends paid back</span>
        </div>
        <div className="legend">
          <span>
            <i className="swatch" style={{ background: "var(--series-2)" }} /> Alone
          </span>
          <span>
            <i className="swatch" style={{ background: "var(--series-1)" }} /> With friends
          </span>
          <span>
            <i className="swatch" style={{ background: "var(--axis)" }} /> Not tagged
          </span>
        </div>
      </div>
      <div style={{ height: 260 }}>
        <ResponsiveContainer>
          <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis dataKey="month" tickFormatter={monthShortLabel} {...axis} />
            <YAxis tickFormatter={compact} width={48} {...axis} axisLine={false} />
            <Tooltip content={<ChartTip />} cursor={{ fill: "var(--surface-2)" }} />
            <Bar dataKey="a" stackId="s" name="Alone" fill="var(--series-2)" maxBarSize={24} stroke="var(--surface)" strokeWidth={1} />
            <Bar dataKey="f" stackId="s" name="With friends" fill="var(--series-1)" maxBarSize={24} stroke="var(--surface)" strokeWidth={1} />
            <Bar dataKey="u" stackId="s" name="Not tagged" fill="var(--axis)" maxBarSize={24} radius={[4, 4, 0, 0]} stroke="var(--surface)" strokeWidth={1} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

function MonthTable({ o, onPick, picked }: { o: EatingOverview; onPick: (m: string) => void; picked: string }) {
  const cell = (v: { n: number; net: number }) => (v.n ? <>{v.n}× · {money0(v.net)}</> : <span className="dim">–</span>);
  return (
    <section className="card">
      <div className="card-head">
        <h2>Month by month</h2>
        <span className="sub">click a month to see its meals</span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Month</th>
              <th className="num">Alone</th>
              <th className="num">With friends</th>
              <th className="num">Not tagged</th>
              <th className="num">Paid back</th>
              <th className="num">Total net</th>
            </tr>
          </thead>
          <tbody>
            {o.months
              .slice()
              .reverse()
              .map((m) => (
                <tr key={m.month} className={`clickable ${picked === m.month ? "selected" : ""}`} onClick={() => onPick(m.month)}>
                  <td style={{ whiteSpace: "nowrap" }}>{monthLabel(m.month)}</td>
                  <td className="num">{cell(m.alone)}</td>
                  <td className="num">{cell(m.friends)}</td>
                  <td className="num">{cell(m.untagged)}</td>
                  <td className="num">{m.repaid ? money0(m.repaid) : <span className="dim">–</span>}</td>
                  <td className="num">
                    <b>{money0(m.total.net)}</b>
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
