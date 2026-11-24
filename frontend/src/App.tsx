import { Component, ReactNode, useEffect, useState } from "react";
import Dashboard from "./pages/Dashboard";
import ComparePage from "./pages/Compare";
import Transactions from "./pages/Transactions";
import RecurringPage from "./pages/Recurring";
import ImportPage from "./pages/Import";
import Rules from "./pages/Rules";
import SavingsPage from "./pages/Savings";
import EatingPage from "./pages/Eating";
import PatternsPage from "./pages/Patterns";
import { api, DataStatus } from "./api";
import { day, setMainCurrency } from "./format";

/** Tiny hash router: "#/transactions?month=2026-10&category=3" */
export interface Route {
  page: string;
  params: URLSearchParams;
}

function readRoute(): Route {
  const [path, query] = window.location.hash.replace(/^#\/?/, "").split("?");
  return { page: path || "dashboard", params: new URLSearchParams(query) };
}

export function navigate(page: string, params: Record<string, string | number | undefined | null> = {}) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const q = p.toString();
  window.location.hash = `/${page}${q ? `?${q}` : ""}`;
}

const PAGES: { id: string; label: string }[] = [
  { id: "dashboard", label: "Overview" },
  { id: "compare", label: "Compare months" },
  { id: "transactions", label: "Transactions" },
  { id: "recurring", label: "Recurring costs" },
  { id: "eating", label: "Eating out" },
  { id: "savings", label: "Savings" },
  { id: "patterns", label: "Spending patterns" },
  { id: "rules", label: "Categories & rules" },
  { id: "import", label: "Import" },
];

export default function App() {
  const [route, setRoute] = useState(readRoute);
  // the main currency has to be known before any amount is shown
  const [ready, setReady] = useState(false);
  useEffect(() => {
    api
      .currency()
      .then((c) => setMainCurrency(c.main))
      .catch(() => undefined)
      .finally(() => setReady(true));
  }, []);
  useEffect(() => {
    const onHash = () => setRoute(readRoute());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  if (!ready) return null;

  let content;
  switch (route.page) {
    case "compare":
      content = <ComparePage params={route.params} />;
      break;
    case "transactions":
      content = <Transactions params={route.params} />;
      break;
    case "recurring":
      content = <RecurringPage />;
      break;
    case "eating":
      content = <EatingPage params={route.params} />;
      break;
    case "savings":
      content = <SavingsPage params={route.params} />;
      break;
    case "patterns":
      content = <PatternsPage params={route.params} />;
      break;
    case "rules":
      content = <Rules />;
      break;
    case "import":
      content = <ImportPage />;
      break;
    default:
      content = <Dashboard params={route.params} />;
  }

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark" aria-hidden>
            <svg width="16" height="16" viewBox="0 0 32 32">
              <path d="M8 24V15M14 24V9M20 24v-7M26 24V12" stroke="white" strokeWidth="3.5" strokeLinecap="round" />
            </svg>
          </span>
          Finance Control
        </div>
        <nav className="nav">
          {PAGES.map((p) => (
            <a key={p.id} href={`#/${p.id}`} className={route.page === p.id || (p.id === "dashboard" && !PAGES.some((x) => x.id === route.page)) ? "active" : ""}>
              {p.label}
            </a>
          ))}
        </nav>
        <DataFreshness refreshKey={window.location.hash} />
      </aside>
      <main>
        <PageErrorBoundary key={window.location.hash}>{content}</PageErrorBoundary>
      </main>
    </div>
  );
}

const DAY_MS = 86_400_000;
const daysBetween = (a: string, b: string) => Math.round((Date.parse(b) - Date.parse(a)) / DAY_MS);

/** How current each imported source is. Reloaded on every navigation so it updates after an import. */
function DataFreshness({ refreshKey }: { refreshKey: string }) {
  const [rows, setRows] = useState<DataStatus[] | null>(null);
  useEffect(() => {
    api.dataStatus().then(setRows).catch(() => setRows(null));
  }, [refreshKey]);
  if (!rows?.length) return null;

  const newest = rows.reduce((m, r) => (r.last_date > m ? r.last_date : m), rows[0].last_date);
  return (
    <div className="freshness" title="Date of the newest imported transaction per source">
      <div className="freshness-title">Data until</div>
      {rows.map((r) => {
        const behind = daysBetween(r.last_date, newest);
        const lagging = behind > 7;
        return (
          <div key={r.id} className={`freshness-row ${lagging ? "lagging" : ""}`}>
            <span title={r.name}>{r.name}</span>
            <b>{day(r.last_date)}</b>
            {lagging && (
              <div className="freshness-note">
                {behind} days behind the newest data,{" "}
                {r.kind === "card" ? "newer card purchases not in yet" : "import a newer export"}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

/** A page that crashes shows a message instead of blanking the whole app; the menu keeps working
 *  and the next navigation (new key) tries again. */
class PageErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="card empty">
        <p>This page couldn't be shown.</p>
        <p className="dim">{this.state.error.message}</p>
        <button className="btn" onClick={() => this.setState({ error: null })}>
          Try again
        </button>
      </div>
    );
  }
}
