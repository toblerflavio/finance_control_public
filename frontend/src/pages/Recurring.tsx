import { Fragment, useEffect, useMemo, useState } from "react";
import { api, IrregularService, Recurring, RecurringServices } from "../api";
import { day, money, money0, cur } from "../format";

const FREQ_LABEL: Record<string, string> = {
  weekly: "weekly",
  monthly: "monthly",
  "bi-monthly": "every 2 months",
  quarterly: "every 3 months",
  "half-yearly": "every 6 months",
  yearly: "yearly",
};

type View = "active" | "review" | "cancelled" | "stopped" | "ignored";

// local date (toISOString would give the UTC date, i.e. "yesterday" shortly after midnight)
const today = () => new Date().toLocaleDateString("sv-SE");

/** Groups shared with the Overview page. */
export function groupRecurring(all: Recurring[]) {
  const notIgnored = all.filter((r) => r.status !== "ignored");
  // a cancelled subscription only counts again when it was charged after the cancellation
  const stillPaying = (r: Recurring) => r.status !== "cancelled" || r.alert === "charged_after_cancel";
  // only two monthly payments and then nothing: a subscription you tried and cancelled
  const shortEnded = (r: Recurring) => r.tags.includes("short") && !r.active && r.status === "new";
  return {
    active: notIgnored.filter((r) => r.active && stillPaying(r)),
    review: notIgnored.filter((r) => (r.active && r.status === "new") || r.alert !== null),
    cancelled: all.filter((r) => r.status === "cancelled" || shortEnded(r)),
    stopped: notIgnored.filter((r) => !r.active && r.status !== "cancelled" && !shortEnded(r)),
    ignored: all.filter((r) => r.status === "ignored"),
    chargedAfterCancel: all.filter((r) => r.alert === "charged_after_cancel"),
  };
}

/** "SubscribeStar" and "Subscribestar" are one service (same rule as the backend). */
const serviceKey = (merchant: string) => merchant.trim().toLowerCase();

type Row = { kind: "single"; item: Recurring } | { kind: "group"; key: string; items: Recurring[] };

/** Several subscriptions of the same service (e.g. Patreon creators) become one group. */
function groupByService(list: Recurring[]): Row[] {
  const byKey = new Map<string, Recurring[]>();
  for (const r of list) {
    const k = serviceKey(r.merchant);
    byKey.set(k, [...(byKey.get(k) ?? []), r]);
  }
  const rows: Row[] = [];
  const seen = new Set<string>();
  for (const r of list) {
    const k = serviceKey(r.merchant);
    if (seen.has(k)) continue;
    seen.add(k);
    const items = byKey.get(k)!;
    rows.push(items.length > 1 ? { kind: "group", key: k, items } : { kind: "single", item: r });
  }
  return rows;
}

const spentSince = (history: { date: string; amount: number }[], from: string | null) =>
  from ? history.filter((h) => h.date >= from).reduce((s, h) => s + h.amount, 0) : 0;

export default function RecurringPage() {
  const [items, setItems] = useState<Recurring[] | null>(null);
  const [svc, setSvc] = useState<RecurringServices | null>(null);
  const [openGroups, setOpenGroups] = useState<Set<string>>(new Set());
  const [view, setView] = useState<View>("active");
  const [open, setOpen] = useState<string | null>(null);
  const [cancelFor, setCancelFor] = useState<{ key: string; date: string } | null>(null);

  const load = () => {
    api.recurring().then(setItems);
    api.recurringServices().then(setSvc);
  };
  useEffect(() => {
    load();
  }, []);

  const groups = useMemo(() => groupRecurring(items ?? []), [items]);

  async function mark(r: Recurring, status: Recurring["status"], date?: string) {
    await api.markRecurring(r, status, date);
    setCancelFor(null);
    load();
  }

  if (items === null) return null;

  const active = groups.active;
  const monthly = active.reduce((s, r) => s + r.monthly_cost, 0);
  const small = active.filter((r) => r.monthly_cost < 15);
  const priceUp = active.filter((r) => r.tags.includes("price up"));
  const savedByCancel = groups.cancelled.filter((r) => !r.alert).reduce((s, r) => s + r.yearly_cost, 0);
  const list = groups[view];
  const rows = groupByService(list);
  const from = svc?.window_from ?? null;
  const toggleGroup = (k: string) =>
    setOpenGroups((prev) => {
      const next = new Set(prev);
      if (next.has(k)) next.delete(k);
      else next.add(k);
      return next;
    });

  const renderItem = (r: Recurring, nested: boolean) => (
    <Fragment key={r.key}>
      <tr
        className={`clickable ${nested ? "nested" : ""} ${r.alert === "charged_after_cancel" ? "alert-row" : ""} ${r.status === "cancelled" && !r.alert ? "faded" : ""}`}
        onClick={() => setOpen(open === r.key ? null : r.key)}
      >
        <td className="merchant-cell">
          {nested ? <span className="dim">{money(r.amount)} subscription</span> : r.merchant}
          <div className="dim">
            {nested ? `since ${day(r.first_date)}` : r.category ?? "Uncategorized"}
            {r.per_event > 1 && ` · ${r.per_event}× per charge`}
          </div>
          <div style={{ marginTop: 2 }}>
            <StatusPills r={r} />
          </div>
        </td>
        <td>{FREQ_LABEL[r.frequency] ?? r.frequency}</td>
        <td className="num">{money(r.amount)}</td>
        <td className="num">{money(r.monthly_cost)}</td>
        <td className="num">{money(r.yearly_cost)}</td>
        <td className="num">{money(spentSince(r.history, from))}</td>
        <td className="dim">{day(r.last_date)}</td>
        <td className="dim">{r.status === "cancelled" && !r.alert ? "–" : r.active ? day(r.next_expected) : "stopped"}</td>
        <td onClick={(e) => e.stopPropagation()}>
          <div className="actions">
            <Actions r={r} mark={mark} onCancel={() => setCancelFor({ key: r.key, date: today() })} />
          </div>
        </td>
      </tr>
      {cancelFor?.key === r.key && (
        <tr>
          <td colSpan={COLS} style={{ background: "var(--surface-2)" }}>
            <div className="toolbar" style={{ margin: 0 }}>
              <span>
                When did you cancel <b>{r.merchant}</b>? Any charge after this date will be flagged.
              </span>
              <input type="date" value={cancelFor.date} max={today()} onChange={(e) => setCancelFor({ ...cancelFor, date: e.target.value })} />
              <button className="btn small primary" disabled={!cancelFor.date} onClick={() => mark(r, "cancelled", cancelFor.date)}>
                Save as cancelled
              </button>
              <button className="btn small" onClick={() => setCancelFor(null)}>
                Close
              </button>
            </div>
          </td>
        </tr>
      )}
      {open === r.key && (
        <tr>
          <td colSpan={COLS} style={{ background: "var(--surface-2)" }}>
            <History
              history={r.history}
              first={r.first_date}
              merchant={r.merchant}
              crit={(d) => r.status === "cancelled" && !!r.marked_at && d > r.marked_at}
            />
          </td>
        </tr>
      )}
    </Fragment>
  );

  const renderGroup = (key: string, group: Recurring[]) => {
    const isOpen = openGroups.has(key);
    const running = group.filter((r) => r.active && (r.status !== "cancelled" || r.alert));
    const monthlySum = group.reduce((s, r) => s + r.monthly_cost, 0);
    const yearlySum = group.reduce((s, r) => s + r.yearly_cost, 0);
    const last = group.reduce((m, r) => (r.last_date > m ? r.last_date : m), group[0].last_date);
    const nexts = running.map((r) => r.next_expected).sort();
    const alerts = group.filter((r) => r.alert || (r.status === "new" && r.active)).length;
    const priceUps = group.filter((r) => r.tags.includes("price up") && r.alert !== "price_changed").length;
    return (
      <Fragment key={`g:${key}`}>
        <tr className="clickable group-row" onClick={() => toggleGroup(key)}>
          <td className="merchant-cell">
            <span className="caret">{isOpen ? "▾" : "▸"}</span> {group[0].merchant}
            <div className="dim">
              {group[0].category ?? "Uncategorized"} · {group.length} subscriptions in this list
            </div>
            {!isOpen && (alerts > 0 || priceUps > 0) && (
              <div style={{ marginTop: 2 }}>
                {alerts > 0 && <span className="pill info">{alerts} to look at</span>}
                {priceUps > 0 && <span className="pill crit">price up on {priceUps}</span>}
              </div>
            )}
          </td>
          <td className="dim">{group.length} together</td>
          <td className="num dim">–</td>
          <td className="num">
            <b>{money(monthlySum)}</b>
          </td>
          <td className="num">
            <b>{money(yearlySum)}</b>
          </td>
          <td className="num" title="Everything paid to this service in the last 12 months, including one-off charges">
            <b>{money(svc?.services[key]?.total ?? group.reduce((s, r) => s + spentSince(r.history, from), 0))}</b>
          </td>
          <td className="dim">{day(last)}</td>
          <td className="dim">{nexts.length ? day(nexts[0]) : "–"}</td>
          <td></td>
        </tr>
        {isOpen && group.map((r) => renderItem(r, true))}
      </Fragment>
    );
  };

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Recurring costs</h1>
          <p>Subscriptions, insurance, phone and other payments that repeat on a regular schedule, detected automatically from your transactions.</p>
        </div>
      </div>

      {groups.chargedAfterCancel.length > 0 && (
        <div className="notice crit">
          <b>⚠ Charged again after you cancelled:</b>{" "}
          {groups.chargedAfterCancel
            .map((r) => `${r.merchant} (${r.charges_after_cancel.length}× since ${day(r.marked_at!)})`)
            .join(", ")}
          . The cancellation probably didn't go through — check with the provider.
        </div>
      )}

      {items.length === 0 ? (
        <div className="card empty">
          <h2>Nothing detected yet</h2>
          <p>
            Detection needs at least 3 charges of the same payment (2 for yearly ones). Import <b>6–12 months</b> of
            history from both your account and your card to find them all.
          </p>
        </div>
      ) : (
        <>
          <div className="tiles">
            <div className="tile">
              <div className="label">Fixed costs per month</div>
              <div className="value">
                {money0(monthly)}
                <small>{cur()}</small>
              </div>
              <div className="delta">
                {money0(monthly * 12)} per year · {active.length} recurring payments
              </div>
            </div>
            <div className="tile">
              <div className="label">Digital subscriptions, last 12 months</div>
              <div className="value">
                {money0(svc?.digital?.total ?? 0)}
                <small>{cur()}</small>
              </div>
              <div className="delta">
                {svc?.digital
                  ? `${svc.digital.services} services${svc.digital.irregular_total ? ` · ${money0(svc.digital.irregular_total)} without fixed rhythm` : ""}`
                  : "category Subscriptions & Digital"}
              </div>
            </div>
            <div className="tile">
              <div className="label">Small ones (&lt; 15 {cur()} / month)</div>
              <div className="value">
                {money0(small.reduce((s, r) => s + r.yearly_cost, 0))}
                <small>{cur()} / year</small>
              </div>
              <div className="delta">{small.length} payments that are easy to forget</div>
            </div>
            <div className="tile">
              <div className="label">Saved by cancelling</div>
              <div className="value">
                {money0(savedByCancel)}
                <small>{cur()} / year</small>
              </div>
              <div className="delta">
                {priceUp.length > 0 ? `price increases: ${[...new Set(priceUp.map((r) => r.merchant))].join(", ")}` : "no price increases in the last 6 months"}
              </div>
            </div>
          </div>

          <section className="card">
            <div className="toolbar">
              {(
                [
                  ["active", `Active (${groups.active.length})`],
                  ["review", `To review (${groups.review.length})`],
                  ["cancelled", `Cancelled (${groups.cancelled.length})`],
                  ["stopped", `Stopped (${groups.stopped.length})`],
                  ["ignored", `False positives (${groups.ignored.length})`],
                ] as [View, string][]
              ).map(([v, label]) => (
                <button key={v} className={`btn small ${view === v ? "on" : ""}`} onClick={() => setView(v)}>
                  {label}
                </button>
              ))}
            </div>
            <p className="dim" style={{ margin: "0 0 10px" }}>
              <b>Known</b>: you're aware of it and keep it. <b>Cancelled</b>: you cancelled it — you'll be warned if it's charged
              again. <b>False positive</b>: not a real recurring payment, hidden from the totals.
            </p>
            {list.length === 0 ? (
              <div className="empty">Nothing here.</div>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Merchant</th>
                      <th>How often</th>
                      <th className="num">Amount</th>
                      <th className="num">Per month</th>
                      <th className="num">Per year</th>
                      <th className="num" title="Actually paid in the last 12 months">Last 12 mo.</th>
                      <th>Last charge</th>
                      <th>Next expected</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((row) => (row.kind === "group" ? renderGroup(row.key, row.items) : renderItem(row.item, false)))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {svc && <Irregular list={svc.irregular} from={svc.window_from} />}
        </>
      )}
    </>
  );
}

const COLS = 9;

function History({
  history,
  first,
  merchant,
  crit,
}: {
  history: { id: number; date: string; amount: number }[];
  first: string;
  merchant: string;
  crit?: (date: string) => boolean;
}) {
  return (
    <>
      <div className="dim" style={{ marginBottom: 6 }}>
        {history.length} charges since {day(first)}:
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
        {history
          .slice()
          .reverse()
          .map((h) => (
            <span key={h.id} className={`pill ${crit?.(h.date) ? "crit" : ""}`}>
              {day(h.date)} · {money(h.amount)}
            </span>
          ))}
      </div>
      <div style={{ marginTop: 8 }}>
        <a href={`#/transactions?merchant=${encodeURIComponent(merchant)}`}>All transactions of {merchant} →</a>
      </div>
    </>
  );
}

function Irregular({ list, from }: { list: IrregularService[]; from: string | null }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2>Regular, but no fixed rhythm</h2>
          <span className="sub">
            digital services paid at least 6 times in 4+ different months since {from ? day(from) : "–"}, that the list above
            doesn't cover
          </span>
        </div>
      </div>
      {list.length === 0 ? (
        <div className="empty">Nothing found — every frequent digital payment has a fixed rhythm.</div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Service</th>
                <th>How often</th>
                <th className="num">Typical charge</th>
                <th className="num">Per month (avg)</th>
                <th className="num">Last 12 mo.</th>
                <th>Last charge</th>
              </tr>
            </thead>
            <tbody>
              {list.map((x) => (
                <Fragment key={x.key}>
                  <tr className="clickable" onClick={() => setOpen(open === x.key ? null : x.key)}>
                    <td className="merchant-cell">
                      {x.merchant}
                      <div className="dim">
                        {x.category}
                        {x.merchants.length > 1 && ` · also booked as ${x.merchants.filter((m) => m !== x.merchant).join(", ")}`}
                      </div>
                    </td>
                    <td>
                      {x.n}× in {x.months} months
                    </td>
                    <td className="num">{money(x.typical)}</td>
                    <td className="num">{money(x.per_month)}</td>
                    <td className="num">
                      <b>{money(x.total)}</b>
                    </td>
                    <td className="dim">{day(x.last_date)}</td>
                  </tr>
                  {open === x.key && (
                    <tr>
                      <td colSpan={6} style={{ background: "var(--surface-2)" }}>
                        <History history={x.history} first={x.first_date} merchant={x.merchant} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function StatusPills({ r }: { r: Recurring }) {
  if (r.alert === "charged_after_cancel") {
    const last = r.charges_after_cancel[r.charges_after_cancel.length - 1];
    return (
      <span className="pill crit">
        ⚠ cancelled {day(r.marked_at!)}, but charged {r.charges_after_cancel.length}× since (last {day(last.date)}: {money(last.amount)})
      </span>
    );
  }
  if (r.status === "cancelled") return <span className="pill good">✓ cancelled {day(r.marked_at!)} · no charges since</span>;
  return (
    <>
      {r.status === "new" && r.active && <span className="pill info">new to review</span>}
      {r.status === "known" && <span className="pill">known</span>}
      {r.alert === "price_changed" && (
        <span className="pill warn">
          price changed since you marked it: {money(r.marked_amount)} → {money(r.amount)}
        </span>
      )}
      {r.tags.includes("price up") && r.alert !== "price_changed" && (
        <span className="pill crit">
          price +{r.price_change_pct}% since {day(r.price_change_date!)}
        </span>
      )}
      {r.tags.includes("short") && <span className="pill">only 2 payments{!r.active && ` · last ${day(r.last_date)}`}</span>}
      {r.tags.includes("small") && <span className="pill">small</span>}
      {r.tags.includes("new") && <span className="pill warn">started recently</span>}
    </>
  );
}

function Actions({
  r,
  mark,
  onCancel,
}: {
  r: Recurring;
  mark: (r: Recurring, s: Recurring["status"], date?: string) => void;
  onCancel: () => void;
}) {
  if (r.status === "ignored")
    return (
      <button className="btn small" onClick={() => mark(r, "new")}>
        Restore
      </button>
    );
  if (r.status === "cancelled")
    return (
      <>
        {r.alert && (
          <button className="btn small" onClick={onCancel} title="You cancelled again (or the late charge was the final one): set a new cancellation date">
            Cancelled again…
          </button>
        )}
        <button className="btn small" onClick={() => mark(r, "known")} title="You didn't cancel it after all">
          Undo cancel
        </button>
      </>
    );
  const shortEnded = r.tags.includes("short") && !r.active && r.status === "new";
  return (
    <>
      {!shortEnded && (r.status === "new" || r.alert === "price_changed") && (
        <button className="btn small" onClick={() => mark(r, "known")} title={r.alert ? "Accept the new price" : "I know about this one"}>
          ✓ {r.alert ? "OK" : "Known"}
        </button>
      )}
      <button className="btn small" onClick={onCancel} title="You cancelled it: you'll be warned if it is charged again">
        Cancelled…
      </button>
      <button className="btn small" onClick={() => mark(r, "ignored")} title="Not a real recurring payment: hide it from the list and the totals">
        False positive
      </button>
    </>
  );
}
