import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, SavingsDestination, SavingsOverview } from "../api";
import { compact, day, money, money0, monthLabel, monthShortLabel, cur } from "../format";
import { navigate } from "../App";

export default function SavingsPage({ params }: { params: URLSearchParams }) {
  const [years, setYears] = useState<number[] | null>(null);
  const [o, setO] = useState<SavingsOverview | null>(null);
  const year = params.get("year") ? Number(params.get("year")) : undefined;

  const load = () =>
    api.savings(year).then((r) => {
      setYears(r.years);
      setO(r.overview);
    });
  useEffect(() => {
    load();
  }, [year]);

  if (years === null) return null;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Savings</h1>
          <p>Money moved to your savings account, pillar 3a and HäschCash, and what you took back out.</p>
        </div>
        <div className="toolbar" style={{ margin: 0 }}>
          {years.map((y) => (
            <button key={y} className={`btn small ${o?.year === y ? "on" : ""}`} onClick={() => navigate("savings", { year: y })}>
              {y}
            </button>
          ))}
        </div>
      </div>

      {!o ? (
        <div className="card empty">No savings transactions yet.</div>
      ) : (
        <>
          {o.data_until && <div className="notice">{o.year} so far — data until {day(o.data_until)}.</div>}
          <Tiles o={o} />
          <MonthChart o={o} />
          <Destinations o={o} onRenamed={load} />
          <MonthTable o={o} />
          <Withdrawals o={o} />
        </>
      )}
    </>
  );
}

function Tiles({ o }: { o: SavingsOverview }) {
  const t = o.totals;
  return (
    <div className="tiles">
      <div className="tile">
        <div className="label">Put into savings</div>
        <div className="value">
          {money0(t.put)}
          <small>{cur()}</small>
        </div>
        <div className="delta">all destinations together</div>
      </div>
      <div className="tile">
        <div className="label">Taken back out</div>
        <div className="value">
          {money0(t.took)}
          <small>{cur()}</small>
        </div>
        <div className="delta">
          {money0(t.took_taxes)} for taxes· {money0(t.took_other)} other
        </div>
      </div>
      <div className="tile">
        <div className="label">Net saved</div>
        <div className={`value ${t.net < 0 ? "up-bad" : ""}`}>
          {money0(t.net)}
          <small>{cur()}</small>
        </div>
        <div className="delta">
          put in − taken out
        </div>
      </div>
      <div className="tile">
        <div className="label">Net saved, tax money as reserve</div>
        <div className={`value ${t.net_excl_taxes < 0 ? "up-bad" : ""}`}>
          {money0(t.net_excl_taxes)}
          <small>{cur()}</small>
        </div>
        <div className="delta">withdrawals that paid tax bills not counted</div>
      </div>
    </div>
  );
}

type Tip = { active?: boolean; label?: string; payload?: { payload: SavingsOverview["months"][number] }[] };

function MonthTip({ active, label, payload }: Tip) {
  if (!active || !label || !payload?.length) return null;
  const m = payload[0].payload;
  return (
    <div className="chart-tooltip">
      <div className="t">{monthLabel(label)}</div>
      <div className="row">
        <span>
          <i className="swatch" style={{ background: "var(--series-1)" }} /> Put in
        </span>
        <b>{money(m.put)}</b>
      </div>
      <div className="row">
        <span>
          <i className="swatch" style={{ background: "var(--series-2)" }} /> Taken out
        </span>
        <b>{money(m.took)}</b>
      </div>
      {m.took_taxes > 0 && (
        <div className="row">
          <span className="dim">of which for taxes</span>
          <b>{money(m.took_taxes)}</b>
        </div>
      )}
      <div className="row" style={{ borderTop: "1px solid var(--grid)", marginTop: 4, paddingTop: 4 }}>
        <span>Net</span>
        <b>{money(m.net)}</b>
      </div>
    </div>
  );
}

function MonthChart({ o }: { o: SavingsOverview }) {
  const data = o.months.map((m) => ({ ...m, out: -m.took }));
  const axis = { tick: { fill: "var(--muted)", fontSize: 12 }, tickLine: false, axisLine: { stroke: "var(--axis)" } };
  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2>Per month</h2>
          <span className="sub">put in above the line, taken out below</span>
        </div>
        <div className="legend">
          <span>
            <i className="swatch" style={{ background: "var(--series-1)" }} /> Put in
          </span>
          <span>
            <i className="swatch" style={{ background: "var(--series-2)" }} /> Taken out
          </span>
        </div>
      </div>
      <div style={{ height: 260 }}>
        <ResponsiveContainer>
          <BarChart data={data} stackOffset="sign" margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis dataKey="month" tickFormatter={monthShortLabel} {...axis} />
            <YAxis tickFormatter={compact} width={56} {...axis} axisLine={false} />
            <ReferenceLine y={0} stroke="var(--axis)" />
            <Tooltip content={<MonthTip />} cursor={{ fill: "var(--surface-2)" }} />
            <Bar dataKey="put" stackId="s" name="Put in" fill="var(--series-1)" maxBarSize={24} radius={[4, 4, 0, 0]} />
            <Bar dataKey="out" stackId="s" name="Taken out" fill="var(--series-2)" maxBarSize={24} radius={[0, 0, 4, 4]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

function Destinations({ o, onRenamed }: { o: SavingsOverview; onRenamed: () => void }) {
  const [editing, setEditing] = useState<{ key: string; label: string } | null>(null);

  async function save() {
    if (!editing) return;
    await api.renameSavingsDestination(editing.key, editing.label);
    setEditing(null);
    onRenamed();
  }

  return (
    <section className="card">
      <div className="card-head">
        <h2>Where it went</h2>
        <span className="sub">give your own accounts a name, e.g. "Savings account" or "Säule 3a"</span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Destination</th>
              <th className="num">Put in</th>
              <th className="num">Taken out</th>
              <th className="num">Net</th>
            </tr>
          </thead>
          <tbody>
            {o.destinations.map((d) => (
              <tr key={d.key}>
                <td className="merchant-cell">
                  {editing?.key === d.key ? (
                    <span className="toolbar" style={{ margin: 0 }}>
                      <input
                        type="text"
                        autoFocus
                        value={editing.label}
                        maxLength={60}
                        onChange={(e) => setEditing({ ...editing, label: e.target.value })}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") save();
                          if (e.key === "Escape") setEditing(null);
                        }}
                      />
                      <button className="btn small primary" onClick={save}>
                        Save
                      </button>
                      <button className="btn small" onClick={() => setEditing(null)}>
                        Cancel
                      </button>
                    </span>
                  ) : (
                    <>
                      {d.label}{" "}
                      {d.renamable && (
                        <button className="btn small" onClick={() => setEditing({ key: d.key, label: d.label.startsWith("Own account") ? "" : d.label })}>
                          Rename
                        </button>
                      )}
                      <div className="dim">{destDetail(d)}</div>
                    </>
                  )}
                </td>
                <td className="num">{money(d.put)}</td>
                <td className="num">{d.took ? money(d.took) : "–"}</td>
                <td className={`num ${d.net < 0 ? "up-bad" : ""}`}>{money(d.net)}</td>
              </tr>
            ))}
            <tr>
              <td>
                <b>Total</b>
              </td>
              <td className="num">
                <b>{money(o.totals.put)}</b>
              </td>
              <td className="num">
                <b>{money(o.totals.took)}</b>
              </td>
              <td className={`num ${o.totals.net < 0 ? "up-bad" : ""}`}>
                <b>{money(o.totals.net)}</b>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  );
}

function destDetail(d: SavingsDestination) {
  const parts = [d.renamable ? `account ${d.desc}` : d.desc];
  if (d.goals.length) parts.push(`goal: ${d.goals.join(", ")}`);
  parts.push(`${d.n} bookings`);
  return parts.filter(Boolean).join(" · ");
}

function Cell({ c }: { c?: { put: number; took: number } }) {
  if (!c || (!c.put && !c.took)) return <span className="dim">–</span>;
  return (
    <>
      {c.put > 0 && <div>+{money0(c.put)}</div>}
      {c.took > 0 && <div className="up-bad">−{money0(c.took)}</div>}
    </>
  );
}

function MonthTable({ o }: { o: SavingsOverview }) {
  return (
    <section className="card">
      <div className="card-head">
        <h2>Month by month</h2>
        <span className="sub">+ put in · − taken out</span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Month</th>
              {o.destinations.map((d) => (
                <th key={d.key} className="num" style={{ whiteSpace: "normal", minWidth: 90 }}>
                  {d.label}
                </th>
              ))}
              <th className="num">Net</th>
            </tr>
          </thead>
          <tbody>
            {o.months.map((m) => (
              <tr key={m.month}>
                <td style={{ whiteSpace: "nowrap" }}>
                  {monthLabel(m.month)}
                  {m.took_taxes > 0 && (
                    <div>
                      <span className="pill info">taxes {money0(m.took_taxes)}</span>
                    </div>
                  )}
                </td>
                {o.destinations.map((d) => (
                  <td key={d.key} className="num">
                    <Cell c={m.by[d.key]} />
                  </td>
                ))}
                <td className={`num ${m.net < 0 ? "up-bad" : ""}`}>{m.put || m.took ? <b>{money0(m.net)}</b> : <span className="dim">–</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Withdrawals({ o }: { o: SavingsOverview }) {
  return (
    <section className="card">
      <div className="card-head">
        <h2>Taken out of savings</h2>
        <span className="sub">
          marked "taxes" when tax bills of at least half the amount were paid within 7 days
        </span>
      </div>
      {o.withdrawals.length === 0 ? (
        <div className="empty">Nothing taken out this year.</div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Date</th>
                <th>From</th>
                <th className="num">Amount</th>
                <th>Used for</th>
              </tr>
            </thead>
            <tbody>
              {o.withdrawals.map((w) => (
                <tr key={w.id}>
                  <td>{day(w.date)}</td>
                  <td>{w.from}</td>
                  <td className="num">{money(w.amount)}</td>
                  <td>
                    {w.purpose === "taxes" ? (
                      <>
                        <span className="pill info">taxes (planned)</span>
                        <div className="dim">
                          {w.tax_payments.map((t) => `${day(t.date)} ${t.merchant} ${money(t.amount)}`).join(" · ")}
                        </div>
                      </>
                    ) : (
                      <span className="pill">other</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
