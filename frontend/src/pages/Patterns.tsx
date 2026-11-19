import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, PatternsOverview } from "../api";
import { day, money, money0, cur } from "../format";
import { navigate } from "../App";

const WEEKDAY_LONG = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const axis = { tick: { fill: "var(--muted)", fontSize: 12 }, tickLine: false, axisLine: { stroke: "var(--axis)" } };

function pct(a: number, b: number) {
  return b ? Math.round((a / b - 1) * 100) : 0;
}

export default function PatternsPage({ params }: { params: URLSearchParams }) {
  const [o, setO] = useState<PatternsOverview | null>(null);
  const year = params.get("year") ? Number(params.get("year")) : undefined;
  useEffect(() => {
    api.patterns(year).then(setO);
  }, [year]);
  if (!o) return null;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Spending patterns</h1>
          <p>When you spend your everyday money: by weekday, around payday, in small amounts, and on which days it adds up.</p>
        </div>
        <div className="toolbar" style={{ margin: 0 }}>
          <button className={`btn small ${o.period?.key === "last12" ? "on" : ""}`} onClick={() => navigate("patterns")}>
            Last 12 months
          </button>
          {o.years.map((y) => (
            <button key={y} className={`btn small ${o.period?.key === String(y) ? "on" : ""}`} onClick={() => navigate("patterns", { year: y })}>
              {y}
            </button>
          ))}
        </div>
      </div>

      {!o.period ? (
        <div className="card empty">No data for this period.</div>
      ) : (
        <Content o={o} />
      )}
    </>
  );
}

function Content({ o }: { o: PatternsOverview }) {
  const p = o.period!;
  const t = o.totals;
  const sorted = [...o.weekdays].sort((a, b) => b.per_day - a.per_day);
  const busiest = sorted[0];
  const quietest = sorted[sorted.length - 1];
  const buckets = o.cycle?.buckets ?? [];
  const firstWeek = buckets[0];
  const lastWeek = buckets[buckets.length - 1];

  return (
    <>
      <div className="notice">
        {day(p.start)} – {day(p.end)} ({p.days} days)
        {o.complete_until === p.end && " — ends where both bank and card data end"}. Counts everyday spending only: not{" "}
        {o.excluded.join(", ")}. Single payments of {money0(o.one_offs.limit)} {cur()} or more ({money0(o.one_offs.total)} {cur()}) are left
        out of the patterns and listed at the bottom.
      </div>

      <div className="tiles">
        <div className="tile">
          <div className="label">Everyday spending per day</div>
          <div className="value">
            {money0(t.everyday_per_day)}
            <small>{cur()}</small>
          </div>
          <div className="delta">
            {money0(t.everyday)} in total · {t.no_spend_days} days without spending
          </div>
        </div>
        <div className="tile">
          <div className="label">Most expensive weekday</div>
          <div className="value">{WEEKDAY_LONG[busiest.weekday]}</div>
          <div className="delta">
            {money0(busiest.per_day)} per {busiest.label} · {WEEKDAY_LONG[quietest.weekday]} only {money0(quietest.per_day)}
          </div>
        </div>
        <div className="tile">
          <div className="label">First week after payday</div>
          <div className="value">
            {firstWeek && lastWeek ? `${pct(firstWeek.per_day, lastWeek.per_day) >= 0 ? "+" : ""}${pct(firstWeek.per_day, lastWeek.per_day)}%` : "–"}
          </div>
          <div className="delta">
            {firstWeek && lastWeek ? `${money0(firstWeek.per_day)} per day vs ${money0(lastWeek.per_day)} before the next salary` : "no salary found"}
          </div>
        </div>
        <div className="tile">
          <div className="label">Small purchases (&lt; {money0(o.small.limit)} {cur()})</div>
          <div className="value">
            {money0(o.small.per_month)}
            <small>{cur()} / month</small>
          </div>
          <div className="delta">
            {o.small.n_per_week}× per week · {o.small.share_of_purchases}% of all purchases
          </div>
        </div>
      </div>

      <div className="grid">
        <WeekdayChart o={o} />
        <CycleChart o={o} />
      </div>

      <Heatmap o={o} />

      <div className="grid">
        <TopDays o={o} />
        <div>
          <SmallPurchases o={o} />
          <OneOffs o={o} />
        </div>
      </div>
    </>
  );
}

type Tip = { active?: boolean; payload?: { payload: { label: string; per_day: number; total: number; days: number } }[] };

function DayTip({ active, payload }: Tip) {
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  return (
    <div className="chart-tooltip">
      <div className="t">{d.label}</div>
      <div className="row">
        <span>Per day</span>
        <b>{money(d.per_day)}</b>
      </div>
      <div className="row">
        <span className="dim">
          {money0(d.total)} over {d.days} days
        </span>
      </div>
    </div>
  );
}

function WeekdayChart({ o }: { o: PatternsOverview }) {
  return (
    <section className="card">
      <div className="card-head">
        <h2>By weekday</h2>
        <span className="sub">average {cur()} per day</span>
      </div>
      <div style={{ height: 240 }}>
        <ResponsiveContainer>
          <BarChart data={o.weekdays} margin={{ top: 20, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis dataKey="label" {...axis} />
            <YAxis width={44} {...axis} axisLine={false} />
            <Tooltip content={<DayTip />} cursor={{ fill: "var(--surface-2)" }} />
            <Bar dataKey="per_day" fill="var(--series-1)" maxBarSize={36} radius={[4, 4, 0, 0]}>
              <LabelList dataKey="per_day" position="top" formatter={(v) => money0(Number(v))} style={{ fill: "var(--text-2)", fontSize: 11 }} />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

function CycleChart({ o }: { o: PatternsOverview }) {
  if (!o.cycle) {
    return (
      <section className="card">
        <h2>Around payday</h2>
        <div className="empty">No salary payments found (category Salary).</div>
      </section>
    );
  }
  return (
    <section className="card">
      <div className="card-head">
        <h2>Around payday</h2>
        <span className="sub">average {cur()} per day, counted from your salary (usually the {o.cycle.typical_day}th)</span>
      </div>
      <div style={{ height: 240 }}>
        <ResponsiveContainer>
          <BarChart data={o.cycle.buckets} margin={{ top: 20, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis dataKey="label" {...axis} interval={0} />
            <YAxis width={44} {...axis} axisLine={false} />
            <Tooltip content={<DayTip />} cursor={{ fill: "var(--surface-2)" }} />
            <Bar dataKey="per_day" fill="var(--series-1)" maxBarSize={48} radius={[4, 4, 0, 0]}>
              <LabelList dataKey="per_day" position="top" formatter={(v) => money0(Number(v))} style={{ fill: "var(--text-2)", fontSize: 11 }} />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

function Heatmap({ o }: { o: PatternsOverview }) {
  const max = Math.max(1, ...o.heatmap.flatMap((h) => h.per_week));
  const labels = o.weekdays.map((w) => w.label);
  return (
    <section className="card">
      <div className="card-head">
        <h2>What on which day</h2>
        <span className="sub">{cur()} per week on average · darker = more · biggest categories</span>
      </div>
      <div className="table-wrap">
        <table className="heat">
          <thead>
            <tr>
              <th>Category</th>
              {labels.map((l) => (
                <th key={l} className="num">
                  {l}
                </th>
              ))}
              <th className="num">Per week</th>
            </tr>
          </thead>
          <tbody>
            {o.heatmap.map((h) => {
              const rowMax = Math.max(...h.per_week);
              return (
                <tr key={h.category}>
                  <td>{h.category}</td>
                  {h.per_week.map((v, i) => {
                    const share = v / max;
                    return (
                      <td
                        key={i}
                        className="num heat-cell"
                        style={{ background: `color-mix(in srgb, var(--series-1) ${Math.round(share * 70)}%, transparent)` }}
                        title={`${h.category} on ${WEEKDAY_LONG[i]}s: ${money(v)} per week`}
                      >
                        <span className={share > 0.55 ? "on-dark" : ""}>
                          {v >= 0.5 ? money0(v) : "–"}
                          {v === rowMax && v > 0 && " ▲"}
                        </span>
                      </td>
                    );
                  })}
                  <td className="num">
                    <b>{money0(h.per_week.reduce((s, v) => s + v, 0))}</b>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="dim" style={{ margin: "8px 0 0" }}>▲ the weekday this category costs most</p>
    </section>
  );
}

function TopDays({ o }: { o: PatternsOverview }) {
  return (
    <section className="card">
      <div className="card-head">
        <h2>Most expensive days</h2>
        <span className="sub">all payments, one-offs included</span>
      </div>
      <div className="table-wrap">
        <table>
          <tbody>
            {o.top_days.map((d) => (
              <tr key={d.date}>
                <td style={{ whiteSpace: "nowrap" }}>
                  <a href={`#/transactions?month=${d.date.slice(0, 7)}`}>{day(d.date)}</a>
                  <div className="dim">{d.weekday}</div>
                </td>
                <td className="dim">
                  {d.items.map((i) => `${i.merchant} ${money0(i.amount)}`).join(" · ")}
                  {d.more > 0 && ` · +${d.more} more`}
                </td>
                <td className="num">
                  <b>{money0(d.total)}</b>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function SmallPurchases({ o }: { o: PatternsOverview }) {
  const s = o.small;
  return (
    <section className="card">
      <div className="card-head">
        <h2>Small purchases</h2>
        <span className="sub">
          under {money0(s.limit)} {cur()} · {s.n}× · {money0(s.total)} {cur()} together
        </span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Where</th>
              <th className="num">Times</th>
              <th className="num">Together</th>
            </tr>
          </thead>
          <tbody>
            {s.merchants.map((m) => (
              <tr key={m.merchant}>
                <td>
                  <a href={`#/transactions?merchant=${encodeURIComponent(m.merchant)}`}>{m.merchant}</a>
                </td>
                <td className="num">{m.n}</td>
                <td className="num">{money0(m.total)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function OneOffs({ o }: { o: PatternsOverview }) {
  const [all, setAll] = useState(false);
  const list = all ? o.one_offs.items : o.one_offs.items.slice(0, 6);
  return (
    <section className="card">
      <div className="card-head">
        <h2>Big one-offs</h2>
        <span className="sub">
          {money0(o.one_offs.limit)} {cur()} or more · {o.one_offs.items.length}× · {money0(o.one_offs.total)} {cur()}
        </span>
      </div>
      {o.one_offs.items.length === 0 ? (
        <div className="empty">None in this period.</div>
      ) : (
        <>
          <div className="table-wrap">
            <table>
              <tbody>
                {list.map((i) => (
                  <tr key={i.id}>
                    <td style={{ whiteSpace: "nowrap" }}>{day(i.date!)}</td>
                    <td>
                      {i.merchant}
                      <div className="dim">{i.category}</div>
                    </td>
                    <td className="num">{money0(i.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {o.one_offs.items.length > 6 && (
            <button className="link-btn" style={{ marginTop: 8 }} onClick={() => setAll(!all)}>
              {all ? "Show fewer" : `Show all ${o.one_offs.items.length}`}
            </button>
          )}
        </>
      )}
    </section>
  );
}
