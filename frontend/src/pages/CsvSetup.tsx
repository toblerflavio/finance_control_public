import { ReactNode, useEffect, useState } from "react";
import { api, CsvMapping, CsvPreview, ImportResult } from "../api";
import { cur, day, money } from "../format";

const DELIMITERS: [string, string][] = [
  [";", "Semicolon ;"],
  [",", "Comma ,"],
  ["\t", "Tab"],
  ["|", "Bar |"],
];

// the same day in every format, so you can compare with your file
const DATE_FORMATS: [string, string][] = [
  ["%d.%m.%Y", "31.10.2026"],
  ["%d.%m.%y", "31.10.26"],
  ["%Y-%m-%d", "2026-10-31"],
  ["%d/%m/%Y", "31/10/2026"],
  ["%m/%d/%Y", "10/31/2026"],
  ["%d-%m-%Y", "31-10-2026"],
  ["%Y/%m/%d", "2026/10/31"],
  ["%Y%m%d", "20261031"],
];

function ColumnSelect({
  headers,
  value,
  onChange,
  optional,
}: {
  headers: string[];
  value: number | null;
  onChange: (v: number | null) => void;
  optional?: boolean;
}) {
  return (
    <select value={value ?? ""} onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}>
      <option value="">{optional ? "— none —" : "— choose —"}</option>
      {headers.map((h, i) => (
        <option key={i} value={i}>
          {h || `Column ${i + 1}`}
        </option>
      ))}
    </select>
  );
}

function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <div className="field">
      <label>{label}</label>
      {children}
      {hint && <div className="dim">{hint}</div>}
    </div>
  );
}

/** Set up an unknown CSV once: which column is what. Saved and recognised by the header next time. */
export default function CsvSetup({
  file,
  initial,
  accounts,
  onDone,
  onCancel,
}: {
  file: File;
  initial: CsvPreview;
  accounts: string[];
  onDone: (r: ImportResult) => void;
  onCancel: () => void;
}) {
  const [pv, setPv] = useState(initial);
  const [m, setM] = useState<CsvMapping>({ ...initial.guess, currency: cur() });
  const [accountName, setAccountName] = useState("");
  const [kind, setKind] = useState<"bank" | "card">(initial.guess.out_sign === "positive" ? "card" : "bank");
  const [name, setName] = useState("");
  const [check, setCheck] = useState<CsvPreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const set = (patch: Partial<CsvMapping>) => setM((cur) => ({ ...cur, ...patch }));

  // separator or header line changed: read the file again and start from a fresh guess
  async function reread(delimiter: string, header_row: number | undefined) {
    try {
      const p = await api.csvPreview(file, { delimiter, header_row });
      setPv(p);
      setM({ ...p.guess, currency: m.currency });
      setError(null);
    } catch (e) {
      setError(String(e));
    }
  }

  const mapping: CsvMapping = { ...m, delimiter: pv.delimiter, header_row: pv.header_row, account_name: accountName, account_kind: kind };

  // dry run: show how the transactions come out
  useEffect(() => {
    const t = setTimeout(() => {
      api
        .csvPreview(file, { delimiter: pv.delimiter, header_row: pv.header_row, mapping })
        .then(setCheck)
        .catch((e) => setError(String(e)));
    }, 250);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(mapping)]);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      onDone(await api.saveCsvFormat(file, name.trim() || `${accountName.trim()} CSV`, mapping));
    } catch (e) {
      setError(String(e).replace(/^Error: /, ""));
    } finally {
      setBusy(false);
    }
  }

  const ready = accountName.trim() !== "" && !check?.mapping_error && (check?.parsed ?? 0) > 0;
  const lineNo = (i: number) => i + 1;

  return (
    <section className="card csv-setup" style={{ marginTop: 16 }}>
      <div className="card-head">
        <h2>Set up “{file.name}”</h2>
        <span className="sub">once per bank or card: the app remembers it and recognises the file next time</span>
      </div>

      <h3>1 · The file</h3>
      <div className="form-grid">
        <Field label="Separator">
          <select value={pv.delimiter} onChange={(e) => reread(e.target.value, undefined)}>
            {DELIMITERS.map(([d, l]) => (
              <option key={d} value={d}>
                {l}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Column names are on line" hint="lines above it (account info) are skipped">
          <input
            type="number"
            min={1}
            value={lineNo(pv.header_row)}
            onChange={(e) => {
              const n = Number(e.target.value);
              if (n >= 1) reread(pv.delimiter, n - 1);
            }}
          />
        </Field>
      </div>
      <div className="table-wrap csv-raw">
        <table>
          <thead>
            <tr>
              {pv.headers.map((h, i) => (
                <th key={i}>{h || <span className="dim">Column {i + 1}</span>}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {pv.rows.slice(0, 5).map((r, i) => (
              <tr key={i}>
                {pv.headers.map((_, j) => (
                  <td key={j}>{r[j]}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="dim">{pv.row_count} lines below the column names</div>

      <h3>2 · The account</h3>
      <div className="form-grid">
        <Field label="Account name" hint="a new name creates a new account">
          <input type="text" list="csv-accounts" value={accountName} placeholder="e.g. PostFinance private" onChange={(e) => setAccountName(e.target.value)} />
          <datalist id="csv-accounts">
            {accounts.map((a) => (
              <option key={a} value={a} />
            ))}
          </datalist>
        </Field>
        <Field label="Type">
          <div className="seg">
            <button className={`btn ${kind === "bank" ? "on" : ""}`} onClick={() => setKind("bank")}>
              Bank account
            </button>
            <button className={`btn ${kind === "card" ? "on" : ""}`} onClick={() => setKind("card")}>
              Credit card
            </button>
          </div>
        </Field>
      </div>

      <h3>3 · Which column is what</h3>
      <div className="form-grid">
        <Field label="Date">
          <ColumnSelect headers={pv.headers} value={m.date_col} onChange={(v) => set({ date_col: v })} />
        </Field>
        <Field label="Date looks like">
          <select value={m.date_format} onChange={(e) => set({ date_format: e.target.value })}>
            {DATE_FORMATS.map(([f, l]) => (
              <option key={f} value={f}>
                {l}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Amount" hint="two columns: money out and money in separately">
          <div className="seg">
            <button className={`btn ${m.amount_mode === "signed" ? "on" : ""}`} onClick={() => set({ amount_mode: "signed" })}>
              One column
            </button>
            <button className={`btn ${m.amount_mode === "split" ? "on" : ""}`} onClick={() => set({ amount_mode: "split" })}>
              Two columns
            </button>
          </div>
        </Field>
        {m.amount_mode === "signed" ? (
          <>
            <Field label="Amount column">
              <ColumnSelect headers={pv.headers} value={m.amount_col} onChange={(v) => set({ amount_col: v })} />
            </Field>
            <Field label="Money going out is" hint="cards usually show a purchase as positive">
              <select value={m.out_sign} onChange={(e) => set({ out_sign: e.target.value as CsvMapping["out_sign"] })}>
                <option value="negative">negative (−45.20)</option>
                <option value="positive">positive (45.20)</option>
              </select>
            </Field>
          </>
        ) : (
          <>
            <Field label="Money out (debit / Belastung)">
              <ColumnSelect headers={pv.headers} value={m.debit_col} onChange={(v) => set({ debit_col: v })} />
            </Field>
            <Field label="Money in (credit / Gutschrift)">
              <ColumnSelect headers={pv.headers} value={m.credit_col} onChange={(v) => set({ credit_col: v })} />
            </Field>
          </>
        )}
        <Field label="Numbers look like">
          <select value={m.decimal} onChange={(e) => set({ decimal: e.target.value as CsvMapping["decimal"] })}>
            <option value=".">1'234.50 or 1,234.50</option>
            <option value=",">1.234,50</option>
          </select>
        </Field>
        <Field label="Currency column (optional)" hint="if the file says the currency on each line">
          <ColumnSelect headers={pv.headers} value={m.currency_col} onChange={(v) => set({ currency_col: v })} optional />
        </Field>
        {m.currency_col == null && (
          <Field label="Account currency" hint={`other than ${cur()}: converted with daily exchange rates`}>
            <select value={m.currency ?? cur()} onChange={(e) => set({ currency: e.target.value })}>
              {Array.from(new Set([cur(), "CHF", "EUR", "USD", "GBP"])).map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </Field>
        )}
        <Field label="Transaction ID (optional)" hint="if the file has one: the safest way to skip duplicates">
          <ColumnSelect headers={pv.headers} value={m.id_col} onChange={(v) => set({ id_col: v })} optional />
        </Field>
      </div>
      <Field label="Booking text (one or more columns; the first one names the merchant)">
        <div className="checks">
          {pv.headers.map((h, i) => (
            <label key={i}>
              <input
                type="checkbox"
                checked={m.text_cols.includes(i)}
                onChange={(e) =>
                  set({ text_cols: e.target.checked ? [...m.text_cols, i].sort((a, b) => a - b) : m.text_cols.filter((x) => x !== i) })
                }
              />{" "}
              {h || `Column ${i + 1}`}
            </label>
          ))}
        </div>
      </Field>

      <h3>4 · Check the result</h3>
      {check?.mapping_error ? (
        <div className="notice">{check.mapping_error}</div>
      ) : check?.sample ? (
        <>
          <div className="dim" style={{ marginBottom: 6 }}>
            {check.parsed} transactions
            {check.skipped ? ` · ${check.skipped} lines skipped (no date or amount: totals, notes, empty lines)` : ""}
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Merchant</th>
                  <th>Text</th>
                  <th className="num">Amount</th>
                </tr>
              </thead>
              <tbody>
                {check.sample.map((s, i) => (
                  <tr key={i}>
                    <td style={{ whiteSpace: "nowrap" }}>{day(s.date)}</td>
                    <td>{s.merchant}</td>
                    <td className="dim">{s.text}</td>
                    <td className={`num ${s.amount < 0 ? "" : "down-good"}`}>
                      {money(s.amount)}
                      {s.currency !== cur() && <span className="dim"> {s.currency}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="dim" style={{ marginTop: 6 }}>
            Purchases should be negative and money you receive positive. If it's the other way round, change “Money going out is”.
          </div>
        </>
      ) : (
        <div className="dim">…</div>
      )}

      <div className="form-grid" style={{ marginTop: 14 }}>
        <Field label="Name of this format" hint="shown under “Saved formats”">
          <input type="text" value={name} placeholder={accountName ? `${accountName} CSV` : "e.g. PostFinance account"} onChange={(e) => setName(e.target.value)} />
        </Field>
      </div>
      {error && <div className="error" style={{ marginTop: 8 }}>{error}</div>}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 14 }}>
        <button className="btn primary" disabled={!ready || busy} onClick={save}>
          {busy ? "Importing…" : "Save format and import"}
        </button>
        <button className="btn" onClick={onCancel}>
          Cancel
        </button>
        {!accountName.trim() && <span className="dim" style={{ alignSelf: "center" }}>Name the account first.</span>}
      </div>
    </section>
  );
}
