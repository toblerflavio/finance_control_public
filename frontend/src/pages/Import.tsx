import { useEffect, useRef, useState } from "react";
import { api, CsvFormat, CurrencyStatus, ImportRecord, ImportResult } from "../api";
import { cur, day } from "../format";
import CsvSetup from "./CsvSetup";

export default function ImportPage() {
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<ImportResult[]>([]);
  const [history, setHistory] = useState<ImportRecord[]>([]);
  const [formats, setFormats] = useState<CsvFormat[]>([]);
  const [accounts, setAccounts] = useState<string[]>([]);
  // files of the last upload, so an unknown one can be set up without choosing it again
  const [files, setFiles] = useState<File[]>([]);
  const [setup, setSetup] = useState<number | null>(null); // index into results
  const input = useRef<HTMLInputElement>(null);

  const loadHistory = () => {
    api.imports().then(setHistory);
    api.csvFormats().then(setFormats);
    api.dataStatus().then((d) => setAccounts(d.map((a) => a.name)));
  };
  useEffect(() => {
    loadHistory();
  }, []);

  async function upload(list: File[]) {
    if (!list.length) return;
    setBusy(true);
    setSetup(null);
    setFiles(list);
    try {
      const res = await api.upload(list);
      setResults(res);
      // one unknown file: open its setup right away
      const unknown = res.map((r, i) => (r.needs_mapping ? i : -1)).filter((i) => i >= 0);
      if (unknown.length === 1) setSetup(unknown[0]);
    } catch (e) {
      setResults([{ file: files.map((f) => f.name).join(", "), ok: false, error: String(e) }]);
    } finally {
      setBusy(false);
      loadHistory();
    }
  }

  async function removeFormat(f: CsvFormat) {
    if (!confirm(`Forget the format "${f.name}"? Already imported transactions stay.`)) return;
    await api.deleteCsvFormat(f.id);
    loadHistory();
  }

  async function remove(r: ImportRecord) {
    if (!confirm(`Delete the ${r.rows_new} transactions imported from "${r.filename}"?`)) return;
    await api.deleteImport(r.id);
    loadHistory();
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Import</h1>
          <p>Drop your exports here. Importing the same period twice is safe — duplicates are skipped automatically.</p>
        </div>
      </div>

      <div
        className={`dropzone ${over ? "over" : ""}`}
        onClick={() => input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          upload(Array.from(e.dataTransfer.files));
        }}
      >
        <strong>{busy ? "Importing…" : "Drop CSV files here or click to choose"}</strong>
        SGKB account (Kontoauszug_*.csv), Viseca card (Transactions_*.csv), or a CSV from any other bank or card
        <input
          ref={input}
          type="file"
          accept=".csv,text/csv"
          multiple
          hidden
          onChange={(e) => {
            upload(Array.from(e.target.files ?? []));
            e.target.value = "";
          }}
        />
      </div>

      {results.length > 0 && (
        <section className="card" style={{ marginTop: 16 }}>
          {results.map((r, i) => (
            <div key={i} style={{ padding: "4px 0" }}>
              {r.ok ? (
                <>
                  ✓ <b>{r.file}</b> → {r.account}: <b>{r.new}</b> new, {r.duplicates} already known
                  {r.skipped ? `, ${r.skipped} lines skipped (pending or not a transaction)` : ""}
                  {r.currency && r.currency !== cur() && !r.fx_pending && <span className="dim"> · {r.currency}, converted to {cur()}</span>}
                  {!!r.fx_pending && (
                    <div className="notice warn" style={{ margin: "6px 0 0" }}>
                      {r.fx_pending} transactions in {r.currency} couldn't be converted yet{r.fx_error ? `: ${r.fx_error}` : ""}. They
                      are shown unconverted until you click “Download exchange rates” below.
                    </div>
                  )}
                  {r.date_from && (
                    <span className="dim">
                      {" "}
                      ({day(r.date_from)} – {day(r.date_to!)})
                    </span>
                  )}
                </>
              ) : r.needs_mapping ? (
                <span>
                  ? <b>{r.file}</b>: new format, the app doesn't know its columns yet.{" "}
                  {setup !== i && files.some((f) => f.name === r.file) && (
                    <button className="btn small primary" onClick={() => setSetup(i)}>
                      Set it up
                    </button>
                  )}
                </span>
              ) : (
                <span className="error">
                  ✕ <b>{r.file}</b>: {r.error}
                </span>
              )}
            </div>
          ))}
          {results.some((r) => r.ok && r.new) && (
            <div style={{ marginTop: 8 }}>
              <a href="#/dashboard">Go to the overview →</a> · <a href="#/transactions?uncategorized=1">Categorize unknown merchants →</a>
            </div>
          )}
        </section>
      )}

      {setup !== null && results[setup]?.preview && files.find((f) => f.name === results[setup].file) && (
        <CsvSetup
          key={results[setup].file}
          file={files.find((f) => f.name === results[setup].file)!}
          initial={results[setup].preview!}
          accounts={accounts}
          onCancel={() => setSetup(null)}
          onDone={(r) => {
            setResults((cur) => cur.map((x, i) => (i === setup ? r : x)));
            setSetup(null);
            loadHistory();
          }}
        />
      )}

      <div className="grid" style={{ marginTop: 16 }}>
        <section className="card">
          <h2>How to export</h2>
          <h3 style={{ marginTop: 14 }}>SGKB account (e-banking)</h3>
          <ol className="steps">
            <li>Log in to SGKB e-banking and open your private account.</li>
            <li>Choose the period (e.g. last 12 months) in the transaction list.</li>
            <li>
              Export as <b>CSV</b>. The file is called <code>Kontoauszug_….csv</code>.
            </li>
          </ol>
          <h3 style={{ marginTop: 14 }}>SGKB Visa (Viseca one)</h3>
          <ol className="steps">
            <li>
              Log in to <b>one.viseca.ch</b> (or the one app).
            </li>
            <li>Open Transactions, choose the period and export as <b>CSV</b>.</li>
            <li>
              The file is called <code>Transactions_….csv</code>. Pending transactions are skipped until they are booked.
            </li>
          </ol>
          <p className="dim" style={{ marginTop: 12 }}>
            The monthly Viseca direct debit on your account and the “Ihre Zahlung – Danke” on the card are recognised as a
            credit card bill and not counted as spending, so the card purchases aren’t counted twice.
          </p>
          <h3 style={{ marginTop: 14 }}>Any other bank or card</h3>
          <ol className="steps">
            <li>Export the transactions as <b>CSV</b> from your e-banking or card portal.</li>
            <li>Drop the file here. The first time, you tell the app which column is the date, the amount and the text.</li>
            <li>The app remembers this format and recognises the next export from the same bank by itself.</li>
          </ol>
          <p className="dim" style={{ marginTop: 12 }}>
            If you pay your card bill from your bank account, set the bill on both sides to the category
            “Credit Card Bill” (with “apply to all”), so purchases aren’t counted twice.
          </p>
        </section>

        <section className="card">
          <h2 style={{ marginBottom: 10 }}>Previous imports</h2>
          {history.length === 0 ? (
            <div className="empty">No imports yet.</div>
          ) : (
            <div className="table-wrap">
              <table>
                <tbody>
                  {history.map((h) => (
                    <tr key={h.id}>
                      <td>
                        {h.account}
                        <div className="dim" title={h.filename}>
                          {h.date_from ? `${day(h.date_from)} – ${day(h.date_to!)}` : "no new rows"} · {h.rows_new} new
                          {h.rows_dup ? `, ${h.rows_dup} dup.` : ""}
                        </div>
                      </td>
                      <td className="num">
                        {h.rows_new > 0 && (
                          <button className="btn small danger" onClick={() => remove(h)}>
                            Delete
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {formats.length > 0 && (
            <>
              <h2 style={{ margin: "18px 0 10px" }}>Saved formats</h2>
              <div className="table-wrap">
                <table>
                  <tbody>
                    {formats.map((f) => (
                      <tr key={f.id}>
                        <td>
                          {f.name}
                          <div className="dim">
                            → {f.config.account_name} ({f.config.account_kind === "card" ? "card" : "bank account"})
                          </div>
                        </td>
                        <td className="num">
                          <button className="btn small" onClick={() => removeFormat(f)}>
                            Forget
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </section>
      </div>

      <CurrencyCard />

      {/* a full reload, so the sidebar and every page start from the empty database */}
      <DeleteAll onDone={() => window.location.reload()} />
    </>
  );
}

/** Remove everything that was imported, optionally also your own setup. Can't be undone. */
function DeleteAll({ onDone }: { onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [everything, setEverything] = useState(false);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);

  async function run() {
    setBusy(true);
    try {
      await api.resetData(everything);
      onDone();
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" style={{ marginTop: 16 }}>
      <div className="card-head">
        <h2>Delete all data</h2>
        {!open && (
          <button className="btn small danger" onClick={() => setOpen(true)}>
            Delete all data…
          </button>
        )}
      </div>
      {!open && (
        <div className="dim">Removes all imported transactions and the import list, e.g. before handing over the computer or to start again.</div>
      )}
      {open && (
        <>
          <p>This deletes, and can't be undone:</p>
          <ul className="steps">
            <li>all transactions and accounts, and the list of imports</li>
            <li>everything you set on them: categories chosen by hand, eating-out tags and repayments, decisions on recurring costs, account names on Savings</li>
          </ul>
          <label style={{ display: "block", margin: "10px 0" }}>
            <input type="checkbox" checked={everything} onChange={(e) => setEverything(e.target.checked)} /> Also reset my categories,
            rules, saved CSV formats and settings to the defaults
          </label>
          <p className="dim">
            {everything
              ? "The app will be like a fresh install."
              : "Your categories, rules and saved CSV formats stay, so a new import is sorted the same way."}{" "}
            Your exported CSV files on your computer are not touched.
          </p>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", marginTop: 10 }}>
            <input type="text" value={typed} placeholder='type "delete" to confirm' onChange={(e) => setTyped(e.target.value)} />
            <button className="btn danger" disabled={typed.trim().toLowerCase() !== "delete" || busy} onClick={run}>
              {busy ? "Deleting…" : "Delete all data"}
            </button>
            <button className="btn" onClick={() => { setOpen(false); setTyped(""); }}>
              Cancel
            </button>
          </div>
        </>
      )}
    </section>
  );
}

/** Main currency and exchange rates. Switching recalculates every amount; switching back gives the same numbers. */
function CurrencyCard() {
  const [s, setS] = useState<CurrencyStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.currency().then(setS);
  }, []);
  if (!s) return null;

  async function run(fn: () => Promise<CurrencyStatus>, reload: boolean) {
    setBusy(true);
    setError(null);
    try {
      const next = await fn();
      // every page and label uses the main currency: start fresh
      if (reload) window.location.reload();
      else setS(next);
    } catch (e) {
      setError(String(e).replace(/^Error: /, ""));
    } finally {
      setBusy(false);
    }
  }

  const others = s.currencies.filter((c) => c.currency !== s.main);
  return (
    <section className="card" style={{ marginTop: 16 }}>
      <div className="card-head">
        <h2>Currency</h2>
        <span className="sub">all amounts are shown in the main currency</span>
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
        <span>Main currency</span>
        <div className="seg" role="group" aria-label="Main currency">
          {s.choices.map((c) => (
            <button key={c} className={`btn small ${s.main === c ? "on" : ""}`} disabled={busy} onClick={() => c !== s.main && run(() => api.setCurrency(c), true)}>
              {c}
            </button>
          ))}
        </div>
        {busy && <span className="dim">converting…</span>}
      </div>
      {others.length > 0 ? (
        <p className="dim" style={{ marginTop: 10 }}>
          In other currencies: {others.map((c) => `${c.n} transactions in ${c.currency}`).join(", ")}. They're converted with the
          official daily rate of the European Central Bank for their day
          {s.rates_until ? ` (rates stored up to ${day(s.rates_until)})` : ""}. The original amount stays visible on Transactions.
        </p>
      ) : (
        <p className="dim" style={{ marginTop: 10 }}>All transactions are in {s.main}, no conversion needed.</p>
      )}
      {s.pending > 0 && (
        <div className="notice warn" style={{ marginTop: 8 }}>
          {s.pending} transactions have no exchange rate yet and are shown unconverted.{" "}
          <button className="btn small primary" disabled={busy} onClick={() => run(api.updateRates, true)}>
            Download exchange rates
          </button>
        </div>
      )}
      {error && <div className="error" style={{ marginTop: 8 }}>{error}</div>}
      <p className="dim" style={{ marginTop: 8, fontSize: 12 }}>
        Exchange rates come from frankfurter.dev (free, based on the ECB). Only currencies and dates are sent, never amounts or
        anything else. Each period is downloaded once and then stored. With only {s.main}, nothing is downloaded.
      </p>
    </section>
  );
}
