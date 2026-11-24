import { useEffect, useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, LabelList, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, Comparison, CompareStats } from "../api";
import { compact, cur, day, money, money0, monthLabel, monthShortLabel } from "../format";
import { navigate } from "../App";

const ordinal = (n: number) => {
  const s = n % 100 >= 11 && n % 100 <= 13 ? "th" : ["th", "st", "nd", "rd"][n % 10] ?? "th";
  return `${n}${s}`;
};

/** "highest of 25 months", "3rd lowest of 25", "11th of 25" */
function rankText({ pos, of }: { pos: number; of: number }): { text: string; cls: string } {
  if (of < 3) return { text: "", cls: "" };
  if (pos === 1) return { text: `highest of ${of} months`, cls: "up-bad" };
  if (pos === of) return { text: `lowest of ${of} months`, cls: "down-good" };
  if (pos <= 3) return { text: `${ordinal(pos)} highest of ${of}`, cls: "up-bad" };
  if (pos >= of - 2) return { text: `${ordinal(of - pos + 1)} lowest of ${of}`, cls: "down-good" };
  return { text: `${ordinal(pos)} of ${of}`, cls: "" };
}

/** Difference to a reference, coloured only when it matters (≥ 10% and ≥ 20 of the main currency). */
function Diff({ cur, ref }: { cur: number; ref: number | null | undefined }) {
  if (ref == null) return <span className="dim">–</span>;
  const d = cur - ref;
  // a percentage of an almost-empty typical value (+10'000%) says nothing
  const pct = ref >= 20 ? (d / ref) * 100 : null;
  const big = Math.abs(d) >= 20 && (pct === null || Math.abs(pct) >= 10);
  return (
    <span className={big ? (d > 0 ? "up-bad" : "down-good") : ""}>
      {d >= 0 ? "+" : "−"}
      {money0(Math.abs(d))}
      {pct !== null && big && <span className="dim"> ({Math.abs(pct).toFixed(0)}%)</span>}
    </span>
  );
}

export default function ComparePage({ params }: { params: URLSearchParams }) {
  const month = params.get("month") ?? undefined;
  const catName = params.get("category");
  const [o, setO] = useState<Comparison | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .compare(month)
      .then((r) => {
        setO(r);
        setError(null);
      })
      .catch((e) => setError(String(e.message ?? e)));
  }, [month]);

  const selectedCat = useMemo(() => (catName && o ? o.categories.find((c) => c.category === catName) ?? null : null), [catName, o]);

  if (error) return <p className="error">{error}</p>;
  if (!o) return null;
  if (!o.month)
    return (
      <div className="card empty">
        <h2>Nothing to compare yet</h2>
        <p>
          <a href="#/import">Import your exports</a> first.
        </p>
      </div>
    );

  const m = o.month;
  const list = o.months.map((x) => x.month).reverse(); // newest first
  const idx = list.indexOf(m);
  const go = (to: string) => navigate("compare", { month: to, category: catName ?? undefined });
  const range = o.in_progress ? `1.–${o.cutoff_day}.` : "whole month";
  const t = o.total;
  // last month, on the same days while this one is running
  const prevShort = t.previous ? monthShortLabel(t.previous.month) : null;
  const prevLabel = prevShort ? `${prevShort} ${o.in_progress ? range : ""}`.trim() : null;
  const typicalSpan =
    o.typical_months.length > 0
      ? `${monthLabel(o.typical_months[0])} – ${monthLabel(o.typical_months[o.typical_months.length - 1])}`
      : null;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Compare {monthLabel(m)}</h1>
          <p>
            {o.in_progress ? (
              <>
                Month in progress (data up to {day(o.data_until)}), so it's compared with the <b>same days</b> ({range}) of every other
                month.
              </>
            ) : (
              <>Compared with every other complete month.</>
            )}{" "}
            “Typical” is the median of the {o.typical_months.length} months before
            {typicalSpan ? ` (${typicalSpan})` : ""}: one-off months like the yearly tax bill hardly move it.
          </p>
        </div>
        <div className="toolbar" style={{ margin: 0 }}>
          <button className="btn" disabled={idx >= list.length - 1} onClick={() => go(list[idx + 1])} aria-label="Previous month">
            ←
          </button>
          <select value={m} onChange={(e) => go(e.target.value)} aria-label="Month">
            {list.map((x) => (
              <option key={x} value={x}>
                {monthLabel(x)}
              </option>
            ))}
          </select>
          <button className="btn" disabled={idx <= 0} onClick={() => go(list[idx - 1])} aria-label="Next month">
            →
          </button>
        </div>
      </div>

      <Tiles o={o} range={range} />

      <HistoryChart o={o} cat={selectedCat} onClear={() => navigate("compare", { month })} />

      <section className="card">
        <div className="card-head">
          <div>
            <h2>By category</h2>
            <span className="sub">click a category to see its history in the chart</span>
          </div>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Category</th>
                <th className="num">{o.in_progress ? range : monthShortLabel(m)}</th>
                <th className="num">Typical</th>
                <th className="num">vs typical</th>
                {prevLabel && (
                  <>
                    <th className="num">{prevLabel}</th>
                    <th className="num">vs {prevShort}</th>
                  </>
                )}
                <th>Rank</th>
                <th className="num">{o.in_progress ? "Month estimate" : ""}</th>
                <th className="num">Typical month</th>
              </tr>
            </thead>
            <tbody>
              {o.categories.map((c) => {
                // nothing spent yet: a rank like "14th of 25" would only be noise
                const r = c.part === 0 ? { text: "", cls: "" } : rankText(c.rank);
                const sel = selectedCat?.category === c.category;
                return (
                  <tr
                    key={c.category}
                    className={`clickable ${sel ? "selected" : ""}`}
                    onClick={() => navigate("compare", { month, category: sel ? undefined : c.category })}
                  >
                    <td style={{ whiteSpace: "nowrap", ...(sel ? { fontWeight: 600, color: "var(--accent)" } : {}) }}>{c.category}</td>
                    <td className="num">
                      <a
                        href={`#/transactions?month=${m}&${c.category_id == null ? "uncategorized=1" : `category=${c.category_id}`}`}
                        onClick={(e) => e.stopPropagation()}
                      >
                        {money(c.part)}
                      </a>
                    </td>
                    <td className="num">{c.typical_part != null ? money0(c.typical_part) : "–"}</td>
                    <td className="num">
                      <Diff cur={c.part} ref={c.typical_part} />
                    </td>
                    {prevLabel && <PrevCells now={c.part} prev={c.previous} inProgress={o.in_progress} />}
                    <td className={r.cls} style={{ whiteSpace: "nowrap" }} title={rangeTitle(c)}>
                      {r.text}
                    </td>
                    <td className="num">{o.in_progress ? `≈ ${money0(c.estimate ?? c.part)}` : ""}</td>
                    <td className="num dim">{c.typical_full != null ? money0(c.typical_full) : "–"}</td>
                  </tr>
                );
              })}
              <tr style={{ fontWeight: 600 }}>
                <td>Total</td>
                <td className="num">{money(t.part)}</td>
                <td className="num">{t.typical_part != null ? money0(t.typical_part) : "–"}</td>
                <td className="num">
                  <Diff cur={t.part} ref={t.typical_part} />
                </td>
                {prevLabel && <PrevCells now={t.part} prev={t.previous} inProgress={o.in_progress} />}
                <td className={rankText(t.rank).cls} style={{ whiteSpace: "nowrap" }} title={rangeTitle(t)}>
                  {rankText(t.rank).text}
                </td>
                <td className="num">{o.in_progress ? `≈ ${money0(t.estimate ?? t.part)}` : ""}</td>
                <td className="num dim">{t.typical_full != null ? money0(t.typical_full) : "–"}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      {o.big_payments.length > 0 && (
        <section className="card">
          <div className="card-head">
            <div>
              <h2>Big payments this month</h2>
              <span className="sub">{cur()} 300 or more: these usually explain an unusual month</span>
            </div>
          </div>
          <div className="table-wrap">
            <table>
              <tbody>
                {o.big_payments.map((p) => (
                  <tr key={p.id} className="clickable" onClick={() => navigate("transactions", { month: m, merchant: p.merchant })}>
                    <td className="dim" style={{ whiteSpace: "nowrap" }}>
                      {day(p.date)}
                    </td>
                    <td>
                      {p.merchant}
                      <div className="dim">{p.category}</div>
                    </td>
                    <td className="num">{money(p.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  );
}

function OtherMonth({ label, now, other, inProgress, range }: { label: string; now: number; other: CompareStats["previous"]; inProgress: boolean; range: string }) {
  return (
    <div className="tile">
      <div className="label">{label}</div>
      {other ? (
        <>
          <div className="value">
            {money0(inProgress ? other.part : other.full)}
            <small>
              {cur()} {inProgress ? range : ""}
            </small>
          </div>
          <div className="delta">
            this month <Diff cur={now} ref={inProgress ? other.part : other.full} />
            {inProgress && <> · whole month {money0(other.full)}</>}
          </div>
        </>
      ) : (
        <div className="delta">no data</div>
      )}
    </div>
  );
}

function Tiles({ o, range }: { o: Comparison; range: string }) {
  const t = o.total;
  const r = rankText(t.rank);
  return (
    <div className="tiles">
      <div className="tile">
        <div className="label">Spending {o.in_progress ? range : ""}</div>
        <div className="value">
          {money0(t.part)}
          <small>{cur()}</small>
        </div>
        <div className="delta">
          typical {money0(t.typical_part ?? 0)} · <Diff cur={t.part} ref={t.typical_part} />
        </div>
        {r.text && <div className={`delta ${r.cls}`}>{r.text}</div>}
      </div>
      {o.in_progress ? (
        <div className="tile">
          <div className="label">Whole month (estimate)</div>
          <div className="value">
            ≈ {money0(t.estimate ?? t.part)}
            <small>{cur()}</small>
          </div>
          <div className="delta">
            typical month {money0(t.typical_full ?? 0)} · <Diff cur={t.estimate ?? t.part} ref={t.typical_full} />
          </div>
          <div className="delta">what you spent so far + what usually still comes (rent, end-of-month bills)</div>
        </div>
      ) : (
        <div className="tile">
          <div className="label">Income</div>
          <div className="value">
            {money0(o.income.part)}
            <small>{cur()}</small>
          </div>
          <div className={`delta ${o.income.part - t.part < 0 ? "up-bad" : ""}`}>
            left over {o.income.part - t.part >= 0 ? "+" : "−"}
            {money0(Math.abs(o.income.part - t.part))}
          </div>
          {o.income.typical_full != null && <div className="delta">typical income {money0(o.income.typical_full)}</div>}
        </div>
      )}
      <OtherMonth
        label={t.previous ? monthLabel(t.previous.month) : "Month before"}
        now={t.part}
        other={t.previous}
        inProgress={o.in_progress}
        range={range}
      />
      <OtherMonth
        label={t.last_year ? `A year ago (${monthLabel(t.last_year.month)})` : "A year ago"}
        now={t.part}
        other={t.last_year}
        inProgress={o.in_progress}
        range={range}
      />
    </div>
  );
}

interface Row {
  month: string;
  part: number;
  rest: number;
  full: number;
}

function HistoryChart({ o, cat, onClear }: { o: Comparison; cat: Comparison["categories"][number] | null; onClear: () => void }) {
  const src = cat ? cat.history : o.months;
  const data: Row[] = src.map((x) => ({ month: x.month, part: x.part, rest: Math.max(0, x.full - x.part), full: x.full }));
  const typical = cat ? cat.typical_part : o.total.typical_part;
  // one-off months (the yearly tax bill) would squash all the others: cut them off and label them
  const fulls = data.map((d) => d.full).filter((v) => v > 0).sort((a, b) => a - b);
  const med = fulls.length ? fulls[Math.floor(fulls.length / 2)] : 0;
  const top = fulls.length ? fulls[fulls.length - 1] : 0;
  let cap: number | null = null;
  let ticks: number[] | undefined;
  if (med > 0 && top > med * 2.5) {
    // the smallest round top above twice the median month, in 3-6 even steps
    const want = med * 2;
    const mag = 10 ** Math.floor(Math.log10(want / 4));
    let best: [number, number] | null = null;
    for (const f of [1, 2, 2.5, 5, 10])
      for (let n = 3; n <= 6; n++) {
        const top = f * mag * n;
        if (top >= want && (!best || top < best[0] * best[1] || (top === best[0] * best[1] && n < best[1]))) best = [f * mag, n];
      }
    const [step, n] = best!;
    cap = step * n;
    ticks = Array.from({ length: n + 1 }, (_, i) => i * step);
  }
  const what = cat ? cat.category : "Spending";
  const days = o.in_progress ? `1.–${o.cutoff_day}.` : null;
  const tick = ({ x, y, payload }: { x?: number | string; y?: number | string; payload?: { value: string } }) => (
    <text
      x={x}
      y={Number(y) + 14}
      textAnchor="middle"
      fontSize={12}
      fill={payload?.value === o.month ? "var(--text)" : "var(--muted)"}
      fontWeight={payload?.value === o.month ? 600 : 400}
    >
      {payload ? monthShortLabel(payload.value) : ""}
    </text>
  );
  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2>
            {what} {days ? `on the ${days} of each month` : "per month"}
          </h2>
          <span className="sub">
            {days ? "grey = rest of that month · " : ""}dashed line = typical
            {days ? ` ${days}` : ""}
            {cap ? ` · bars marked ↑ are cut off` : ""} · click a month to compare it
          </span>
        </div>
        <div className="legend">
          <span>
            <i className="swatch" style={{ background: "var(--series-2)" }} /> {monthShortLabel(o.month!)}
          </span>
          <span>
            <i className="swatch" style={{ background: "var(--series-1)" }} /> {days ?? "other months"}
          </span>
          {days && (
            <span>
              <i className="swatch" style={{ background: "var(--axis)" }} /> rest of month
            </span>
          )}
          {cat && (
            <button className="btn small" onClick={onClear}>
              Show all spending
            </button>
          )}
        </div>
      </div>
      <div style={{ height: 280 }}>
        <ResponsiveContainer>
          <BarChart
            data={data}
            margin={{ top: cap ? 22 : 8, right: 8, bottom: 0, left: 0 }}
            onClick={(e) => {
              const mo = (e as { activeLabel?: string } | null)?.activeLabel;
              if (mo) navigate("compare", { month: mo, category: cat?.category });
            }}
          >
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis dataKey="month" tick={tick} tickLine={false} axisLine={{ stroke: "var(--axis)" }} interval="preserveStartEnd" />
            <YAxis
              tickFormatter={compact}
              width={56}
              tick={{ fill: "var(--muted)", fontSize: 12 }}
              tickLine={false}
              axisLine={false}
              domain={cap ? [0, cap] : [0, "auto"]}
              ticks={ticks}
              allowDataOverflow={!!cap}
            />
            <Tooltip
              cursor={{ fill: "var(--surface-2)" }}
              content={({ active, payload, label }) => {
                if (!active || !payload?.length || !label) return null;
                const row = payload[0].payload as Row;
                return (
                  <div className="chart-tooltip">
                    <div className="t">
                      {monthLabel(String(label))} · {what}
                    </div>
                    {days ? (
                      <>
                        <div className="row">
                          <span>{days}</span>
                          <b>{money(row.part)}</b>
                        </div>
                        <div className="row">
                          <span>rest of month</span>
                          <b>{money(row.rest)}</b>
                        </div>
                        <div className="row">
                          <span>whole month</span>
                          <b>{money(row.full)}</b>
                        </div>
                      </>
                    ) : (
                      <div className="row">
                        <span>whole month</span>
                        <b>{money(row.full)}</b>
                      </div>
                    )}
                  </div>
                );
              }}
            />
            {typical != null && typical > 0 && <ReferenceLine y={typical} stroke="var(--text-2)" strokeDasharray="4 4" />}
            <Bar dataKey="part" stackId="m" maxBarSize={24} radius={days ? undefined : [4, 4, 0, 0]} style={{ cursor: "pointer" }}>
              {data.map((d) => (
                <Cell key={d.month} fill={d.month === o.month ? "var(--series-2)" : "var(--series-1)"} />
              ))}
              {cap && <LabelList dataKey="full" content={cutLabel(data, cap)} />}
            </Bar>
            {days && (
              <Bar dataKey="rest" stackId="m" fill="var(--axis)" maxBarSize={24} radius={[4, 4, 0, 0]} style={{ cursor: "pointer" }} />
            )}
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

/** "↑ 22.7K" above a bar that is taller than the chart. */
const cutLabel =
  (data: Row[], cap: number) =>
  (p: { x?: number | string; width?: number | string; index?: number }) => {
    const row = p.index != null ? data[p.index] : undefined;
    if (!row || row.full <= cap) return null;
    return (
      <text x={Number(p.x) + Number(p.width) / 2} y={14} textAnchor="middle" fontSize={11} fill="var(--text-2)">
        ↑ {compact(row.full)}
      </text>
    );
  };

/** Last month's amount (same days while this month is running) and the difference to it. */
function PrevCells({ now, prev, inProgress }: { now: number; prev: CompareStats["previous"]; inProgress: boolean }) {
  const v = prev ? (inProgress ? prev.part : prev.full) : null;
  return (
    <>
      <td className="num">{v != null ? money0(v) : "–"}</td>
      <td className="num">
        <Diff cur={now} ref={v} />
      </td>
    </>
  );
}

const rangeTitle = (c: CompareStats) =>
  c.min_part != null && c.max_part != null ? `other months: lowest ${money(c.min_part)}, highest ${money(c.max_part)}` : undefined;
