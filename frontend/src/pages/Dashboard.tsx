import { Fragment, useEffect, useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, Recurring, Summary, TrendPoint, WeekInfo, WeekTrendPoint } from "../api";
import { groupRecurring } from "./Recurring";
import { compact, day, money, money0, monthLabel, monthShortLabel, pctChange, periodLabel, weekLabel, cur } from "../format";
import { navigate } from "../App";

export default function Dashboard({ params }: { params: URLSearchParams }) {
  const [months, setMonths] = useState<string[] | null>(null);
  const [weeks, setWeeks] = useState<WeekInfo[]>([]);
  const [weekTrend, setWeekTrend] = useState<WeekTrendPoint[]>([]);
  const [catWeekTrend, setCatWeekTrend] = useState<WeekTrendPoint[] | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [trend, setTrend] = useState<TrendPoint[]>([]);
  const [catTrend, setCatTrend] = useState<TrendPoint[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notCancelled, setNotCancelled] = useState<Recurring[]>([]);

  const yearParam = params.get("year");
  const weekParam = params.get("week");
  const isWeek = weekParam !== null;
  const isYear = !isWeek && yearParam !== null;
  const years = useMemo(() => [...new Set((months ?? []).map((m) => m.slice(0, 4)))], [months]);
  const month = params.get("month") ?? months?.[0] ?? null;
  // the period shown: a week ("2026-W48"), a month ("2026-10") or a whole year ("2026")
  const period = isWeek ? weekParam || weeks[0]?.week || null : isYear ? yearParam || years[0] || null : month;
  // trend charts end with the viewed year's December (or the newest month)
  const trendUntil = isYear && period ? `${period}-12` : undefined;
  const selectedCat = params.get("category");
  const selectedCatId = selectedCat ? Number(selectedCat) : null;

  useEffect(() => {
    api.months().then(setMonths).catch((e) => setError(String(e)));
    api.weeks().then(setWeeks).catch(() => {});
    api
      .recurring()
      .then((r) => setNotCancelled(groupRecurring(r).chargedAfterCancel))
      .catch(() => {});
  }, []);

  useEffect(() => {
    api.trend(12, null, trendUntil).then(setTrend).catch(() => {});
  }, [trendUntil]);

  useEffect(() => {
    if (!period) return;
    api.summary(period).then(setSummary).catch((e) => setError(String(e)));
  }, [period]);

  useEffect(() => {
    if (selectedCatId == null) return setCatTrend(null);
    api.trend(12, selectedCatId, trendUntil).then(setCatTrend).catch(() => setCatTrend(null));
  }, [selectedCatId, trendUntil]);

  // week view: the 12 weeks up to the one shown
  const weekUntil = isWeek ? period ?? undefined : undefined;
  useEffect(() => {
    if (!isWeek || !weekUntil) return;
    api.weekTrend(12, null, weekUntil).then(setWeekTrend).catch(() => {});
  }, [isWeek, weekUntil]);
  useEffect(() => {
    if (!isWeek || !weekUntil || selectedCatId == null) return setCatWeekTrend(null);
    api.weekTrend(12, selectedCatId, weekUntil).then(setCatWeekTrend).catch(() => setCatWeekTrend(null));
  }, [isWeek, weekUntil, selectedCatId]);

  if (error) return <p className="error">Could not reach the backend: {error}</p>;
  if (months === null) return null;
  if (months.length === 0)
    return (
      <div className="card empty">
        <h2>No transactions yet</h2>
        <p>
          Start by <a href="#/import">importing your SGKB and Visa exports</a>.
        </p>
      </div>
    );

  const list = isWeek ? weeks.map((w) => w.week) : isYear ? years : months;
  const idx = period ? list.indexOf(period) : 0;
  const unit = isWeek ? "week" : isYear ? "year" : "month";
  const go = (p: string) => navigate("dashboard", { [unit]: p });
  // switching views keeps roughly the same point in time
  const shownWeek = isWeek ? weeks.find((w) => w.week === period) : undefined;
  const anchorMonth = shownWeek ? shownWeek.start.slice(0, 7) : isYear ? months.find((m) => m.startsWith(period ?? "")) : month;
  const toMonth = anchorMonth && months.includes(anchorMonth) ? anchorMonth : months[0];
  const toYear = (anchorMonth ?? years[0] ?? "").slice(0, 4);
  const toWeek = (weeks.find((w) => w.start.slice(0, 7) === anchorMonth || w.end.slice(0, 7) === anchorMonth) ?? weeks[0])?.week;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>{period ? periodLabel(period) : ""}</h1>
          <p>
            Where your money went this {unit}, compared to the {unit} before.
            {summary?.month === period && summary?.in_progress_until && (
              <>
                {" "}
                {isWeek ? "Week" : isYear ? "Year" : "Month"} in progress: data up to {day(summary.in_progress_until)}.
              </>
            )}
          </p>
        </div>
        <div className="toolbar" style={{ margin: 0 }}>
          <div className="seg" role="group" aria-label="Period">
            <button className={`btn small ${isWeek ? "on" : ""}`} disabled={!toWeek} onClick={() => navigate("dashboard", { week: toWeek })}>
              Week
            </button>
            <button className={`btn small ${!isYear && !isWeek ? "on" : ""}`} onClick={() => navigate("dashboard", { month: toMonth })}>
              Month
            </button>
            <button className={`btn small ${isYear ? "on" : ""}`} onClick={() => navigate("dashboard", { year: toYear })}>
              Year
            </button>
          </div>
          <button className="btn" disabled={idx >= list.length - 1} onClick={() => go(list[idx + 1])} aria-label={`Previous ${unit}`}>
            ←
          </button>
          <select value={period ?? ""} onChange={(e) => go(e.target.value)} aria-label={unit}>
            {list.map((m) => (
              <option key={m} value={m}>
                {periodLabel(m)}
              </option>
            ))}
          </select>
          <button className="btn" disabled={idx <= 0} onClick={() => go(list[idx - 1])} aria-label={`Next ${unit}`}>
            →
          </button>
        </div>
      </div>

      {notCancelled.length > 0 && (
        <div className="notice crit">
          <b>⚠ Charged again after you cancelled:</b> {notCancelled.map((r) => r.merchant).join(", ")}.{" "}
          <a href="#/recurring">Check recurring costs →</a>
        </div>
      )}
      {summary && summary.month === period && (
        <>
          {summary.uncategorized_count > 0 && (
            <div className="notice warn">
              {summary.uncategorized_count} transaction{summary.uncategorized_count > 1 ? "s" : ""} this {unit} have no category yet.{" "}
              <a href={`#/transactions?month=${period}&uncategorized=1`}>Categorize them</a> — your choices are remembered for next time.
            </div>
          )}
          <Tiles s={summary} />
          <div className="grid">
            <CategoryBreakdown s={summary} selected={selectedCatId} />
            <Merchants s={summary} />
          </div>
        </>
      )}

      {isWeek && period ? (
        <WeekTrendCard
          data={catWeekTrend && selectedCatId != null ? catWeekTrend : weekTrend}
          week={period}
          name={selectedCatId != null ? summary?.categories.find((c) => c.category_id === selectedCatId)?.category ?? null : null}
          onClose={() => navigate("dashboard", { week: period })}
        />
      ) : catTrend && selectedCatId != null ? (
        <CategoryTrendCard
          data={catTrend}
          name={summary?.categories.find((c) => c.category_id === selectedCatId)?.category ?? "Category"}
          onClose={() => navigate("dashboard", isYear ? { year: period } : { month: period })}
          month={isYear ? null : month}
        />
      ) : (
        <IncomeSpendingCard data={trend} month={isYear ? null : month} year={isYear ? period : null} />
      )}
    </>
  );
}

/** For a year compared with a year that has fewer (or more) months of data, compare the monthly pace. */
function prevScale(s: Summary): { factor: number; note: string } {
  const cur = s.months_with_data;
  const prev = s.previous_months_with_data;
  if (s.kind !== "year" || !prev || !cur || prev === cur) return { factor: 1, note: "" };
  return { factor: cur / prev, note: ` (scaled: only ${prev} months of data)` };
}

function Delta({ cur, prev, upIsGood, unit, note = "" }: { cur: number; prev: number; upIsGood: boolean; unit: string; note?: string }) {
  const pct = pctChange(cur, prev);
  if (pct === null) return <div className="delta">{cur === 0 ? `none last ${unit} either` : `nothing last ${unit}`}</div>;
  const up = pct > 0;
  const cls = Math.abs(pct) < 1 ? "" : up === upIsGood ? "down-good" : "up-bad";
  return (
    <div className="delta">
      <span className={cls}>
        {up ? "▲" : "▼"} {Math.abs(pct).toFixed(0)}%
      </span>{" "}
      vs last {unit} ({money0(prev)}{note})
    </div>
  );
}

function Tiles({ s }: { s: Summary }) {
  const t = s.totals;
  const p = s.previous_totals;
  const unit = s.kind;
  const perMonth = s.kind === "year" && s.months_with_data > 0 ? s.months_with_data : null;
  const { factor, note } = prevScale(s);
  return (
    <div className="tiles">
      <div className="tile">
        <div className="label">Spending</div>
        <div className="value">
          {money0(t.expenses)}
          <small>{cur()}</small>
        </div>
        <Delta cur={t.expenses} prev={p.expenses * factor} upIsGood={false} unit={unit} note={note} />
        {perMonth && <div className="delta">≈ {money0(t.expenses / perMonth)} per month</div>}
      </div>
      <div className="tile">
        <div className="label">Income</div>
        <div className="value">
          {money0(t.income)}
          <small>{cur()}</small>
        </div>
        <Delta cur={t.income} prev={p.income * factor} upIsGood={true} unit={unit} note={note} />
        {perMonth && <div className="delta">≈ {money0(t.income / perMonth)} per month</div>}
      </div>
      <div className="tile">
        <div className="label">Left over (income − spending)</div>
        <div className={`value ${t.net < 0 ? "up-bad" : ""}`}>
          {money0(t.net)}
          <small>{cur()}</small>
        </div>
        <div className="delta">
          {s.withdrawn_for_taxes > 0 && t.net < 0
            ? `includes the tax bill, paid with ${money0(s.withdrawn_for_taxes)} from savings`
            : t.savings_rate !== null && t.income > t.expenses * 0.2
            ? `${t.savings_rate.toFixed(0)}% of income`
            : t.income === 0
              ? `no income booked this ${unit}`
              : unit === "week"
                ? "no salary this week"
                : "salary probably not booked yet"}
        </div>
      </div>
      <div className="tile">
        <div className="label">Savings & pension (net)</div>
        <div className={`value ${t.savings < 0 ? "up-bad" : ""}`}>
          {money0(t.savings)}
          <small>{cur()}</small>
        </div>
        <div className="delta">
          {t.withdrawn > 0 ? (
            <>
              <span className="down-good">+{money0(t.saved)}</span> put aside ·{" "}
              <span className="up-bad">−{money0(t.withdrawn)}</span> taken out
              {s.withdrawn_for_taxes > 0 && <> ({s.withdrawn_for_taxes >= t.withdrawn ? "all" : money0(s.withdrawn_for_taxes)} for taxes, planned)</>}
            </>
          ) : (
            "put aside, not counted as spending"
          )}
          {s.savings_category_id != null && (t.saved > 0 || t.withdrawn > 0) && (
            <>
              {" · "}
              <a href={`#/savings?year=${s.month.slice(0, 4)}`}>details</a>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function CategoryBreakdown({ s, selected }: { s: Summary; selected: number | null }) {
  const month = s.month; // the period: month or year
  const unit = s.kind;
  const periodKey = s.kind;
  const { factor, note } = prevScale(s);
  // amount < 0 = more refunds than spending in that category this month
  const rows = s.categories
    .map((c) => ({ ...c, previous: c.previous * factor }))
    .filter((c) => c.amount !== 0 || c.previous > 0);
  const max = Math.max(1, ...rows.map((c) => Math.max(c.amount, c.previous)));
  return (
    <section className="card">
      <div className="card-head">
        <h2>Spending by category</h2>
        <div className="legend">
          <span>
            <i className="swatch" style={{ background: "var(--series-1)" }} />{" "}
            {s.kind === "year" ? month : s.kind === "week" ? `Week ${Number(month.split("-W")[1])}` : monthShortLabel(month)}
          </span>
          <span>
            <i className="tick-swatch" /> last {unit}
            {note}
          </span>
        </div>
      </div>
      {rows.length === 0 ? (
        <div className="empty">No spending this {unit}.</div>
      ) : (
        <div className="catbars">
          {rows.map((c) => {
            const refund = c.amount < 0;
            const pct = refund || c.previous <= 0 ? null : pctChange(c.amount, c.previous);
            const isSel = c.category_id != null && c.category_id === selected;
            return (
              <Fragment key={c.category}>
                <button
                  className={`name ${isSel ? "selected" : ""}`}
                  title={`Show the 12-month trend for ${c.category}`}
                  onClick={() => c.category_id != null && navigate("dashboard", { [periodKey]: month, category: isSel ? undefined : c.category_id })}
                >
                  {c.category}
                </button>
                <div
                  className="track"
                  title={`${c.category}: ${money(c.amount)} (${c.count} payments) · last ${unit} ${money(c.previous)}${c.avg_3m != null ? ` · ${s.kind === "week" ? "4-week" : "3-month"} avg ${money(c.avg_3m)}` : ""}`}
                >
                  <div className={`bar ${c.category_id == null ? "muted" : ""}`} style={{ width: `${(Math.max(0, c.amount) / max) * 100}%` }} />
                  {c.previous > 0 && <div className="prev-mark" style={{ left: `calc(${(c.previous / max) * 100}% - 1px)` }} />}
                </div>
                <a className={`amt ${refund ? "pos" : ""}`} href={`#/transactions?month=${month}&${c.category_id == null ? "uncategorized=1" : `category=${c.category_id}`}`}>
                  {money(c.amount)}
                </a>
                <span className="chg">
                  {refund ? (
                    <span className="down-good" title="Refunds were larger than the spending in this category">refund</span>
                  ) : pct === null ? (
                    "new"
                  ) : Math.abs(pct) < 1 ? (
                    "±0%"
                  ) : (
                    <span className={pct > 0 ? "up-bad" : "down-good"}>
                      {pct > 0 ? "+" : "−"}
                      {Math.abs(pct).toFixed(0)}%
                    </span>
                  )}
                </span>
              </Fragment>
            );
          })}
        </div>
      )}
    </section>
  );
}

function Merchants({ s }: { s: Summary }) {
  const month = s.month;
  return (
    <section className="card">
      <div className="card-head">
        <h2>Merchants</h2>
        <span className="sub">
          {s.merchants.length > 0 && `${s.merchants.length} · `}by spending
        </span>
      </div>
      {s.merchants.length === 0 ? (
        <div className="empty">Nothing yet.</div>
      ) : (
        <div className="table-wrap scroll-list">
          <table>
            <tbody>
              {s.merchants.map((m) => (
                <tr
                  key={m.merchant}
                  className="clickable"
                  onClick={() => navigate("transactions", { month, merchant: m.merchant })}
                >
                  <td>
                    {m.merchant}
                    <div className="dim">
                      {m.category} · {m.count}×
                    </div>
                  </td>
                  <td className="num">{money(m.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

interface TipProps {
  active?: boolean;
  label?: string;
  payload?: { dataKey: string; value: number; color: string; name: string }[];
}

function ChartTip({ active, payload, label }: TipProps) {
  if (!active || !payload?.length || !label) return null;
  return (
    <div className="chart-tooltip">
      <div className="t">{monthLabel(label)}</div>
      {payload.map((p) => (
        <div className="row" key={p.dataKey}>
          <span>
            <i className="swatch" style={{ background: p.color }} /> {p.name}
          </span>
          <b>{money(p.value)}</b>
        </div>
      ))}
    </div>
  );
}

/** X-axis month label; the month being viewed is emphasised. */
const monthTick =
  (current: string | null) =>
  ({ x, y, payload }: { x?: number | string; y?: number | string; payload?: { value: string } }) => (
    <text
      x={x}
      y={Number(y) + 14}
      textAnchor="middle"
      fontSize={12}
      fill={payload?.value === current ? "var(--text)" : "var(--muted)"}
      fontWeight={payload?.value === current ? 600 : 400}
    >
      {payload ? monthShortLabel(payload.value) : ""}
    </text>
  );

const axisProps = {
  tick: { fill: "var(--muted)", fontSize: 12 },
  tickLine: false,
  axisLine: { stroke: "var(--axis)" },
};

function IncomeSpendingCard({ data, month, year }: { data: TrendPoint[]; month: string | null; year: string | null }) {
  const avg = useMemo(() => {
    const full = data.filter((d) => (d.income ?? 0) > 0);
    return full.length ? full.reduce((s, d) => s + d.expenses, 0) / full.length : null;
  }, [data]);
  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2>Income vs spending{year ? ` ${year}` : ""}</h2>
          <span className="sub">
            {year ? `${data.length} months` : `last ${data.length} months`}
            {avg != null ? ` · average spending ${money0(avg)} ${cur()} / month` : ""} · click a month to open it
          </span>
        </div>
        <div className="legend">
          <span>
            <i className="swatch" style={{ background: "var(--series-1)" }} /> Income
          </span>
          <span>
            <i className="swatch" style={{ background: "var(--series-2)" }} /> Spending
          </span>
        </div>
      </div>
      <div style={{ height: 280 }}>
        <ResponsiveContainer>
          <BarChart
            data={data}
            barGap={2}
            margin={{ top: 8, right: 8, bottom: 0, left: 0 }}
            onClick={(e) => {
              const m = (e as { activeLabel?: string } | null)?.activeLabel;
              if (m) navigate("dashboard", { month: m });
            }}
          >
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis
              dataKey="month"
              {...axisProps}
              tick={monthTick(month)}
            />
            <YAxis tickFormatter={compact} width={56} {...axisProps} axisLine={false} />
            <Tooltip content={<ChartTip />} cursor={{ fill: "var(--surface-2)" }} />
            <Bar dataKey="income" name="Income" fill="var(--series-1)" maxBarSize={24} radius={[4, 4, 0, 0]} style={{ cursor: "pointer" }} />
            <Bar dataKey="expenses" name="Spending" fill="var(--series-2)" maxBarSize={24} radius={[4, 4, 0, 0]} style={{ cursor: "pointer" }} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

function CategoryTrendCard({ data, name, onClose, month }: { data: TrendPoint[]; name: string; onClose: () => void; month: string | null }) {
  const avg = data.length ? data.reduce((s, d) => s + d.expenses, 0) / data.length : 0;
  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2>{name} per month</h2>
          <span className="sub">average {money0(avg)} {cur()} / month over {data.length} months</span>
        </div>
        <button className="btn small" onClick={onClose}>
          Back to income vs spending
        </button>
      </div>
      <div style={{ height: 260 }}>
        <ResponsiveContainer>
          <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis
              dataKey="month"
              {...axisProps}
              tick={monthTick(month)}
            />
            <YAxis tickFormatter={compact} width={56} {...axisProps} axisLine={false} />
            <Tooltip content={<ChartTip />} cursor={{ fill: "var(--surface-2)" }} />
            <Bar dataKey="expenses" name={name} fill="var(--series-1)" maxBarSize={24} radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

/** Spending per week (or one category per week) for the 12 weeks up to the week shown. */
function WeekTrendCard({ data, week, name, onClose }: { data: WeekTrendPoint[]; week: string; name: string | null; onClose: () => void }) {
  // the average of the weeks before the one shown (which may still be running)
  const before = data.filter((d) => d.week !== week);
  const avg = before.length ? before.reduce((s, d) => s + d.expenses, 0) / before.length : 0;
  const tick = ({ x, y, payload }: { x?: number | string; y?: number | string; payload?: { value: string } }) => (
    <text
      x={x}
      y={Number(y) + 14}
      textAnchor="middle"
      fontSize={12}
      fill={payload?.value === week ? "var(--text)" : "var(--muted)"}
      fontWeight={payload?.value === week ? 600 : 400}
    >
      {payload ? `W${Number(payload.value.split("-W")[1])}` : ""}
    </text>
  );
  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2>{name ? `${name} per week` : "Spending per week"}</h2>
          <span className="sub">
            last {data.length} weeks · {before.length} weeks before averaged {money0(avg)} {cur()} (dashed line) · click a week to open it
          </span>
        </div>
        {name && (
          <button className="btn small" onClick={onClose}>
            Back to all spending
          </button>
        )}
      </div>
      <div style={{ height: 260 }}>
        <ResponsiveContainer>
          <BarChart
            data={data}
            margin={{ top: 8, right: 8, bottom: 0, left: 0 }}
            onClick={(e) => {
              const w = (e as { activeLabel?: string } | null)?.activeLabel;
              if (w) navigate("dashboard", { week: w });
            }}
          >
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis dataKey="week" {...axisProps} tick={tick} />
            <YAxis tickFormatter={compact} width={56} {...axisProps} axisLine={false} />
            <Tooltip
              cursor={{ fill: "var(--surface-2)" }}
              content={({ active, payload, label }) =>
                active && payload?.length && label ? (
                  <div className="chart-tooltip">
                    <div className="t">{weekLabel(String(label))}</div>
                    <div className="row">
                      <span>
                        <i className="swatch" style={{ background: "var(--series-1)" }} /> {name ?? "Spending"}
                      </span>
                      <b>{money(Number(payload[0].value))}</b>
                    </div>
                  </div>
                ) : null
              }
            />
            {avg > 0 && <ReferenceLine y={avg} stroke="var(--text-2)" strokeDasharray="4 4" />}
            <Bar dataKey="expenses" name={name ?? "Spending"} fill="var(--series-1)" maxBarSize={28} radius={[4, 4, 0, 0]} style={{ cursor: "pointer" }} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}
