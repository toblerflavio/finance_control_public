export type CategoryKind = "expense" | "income" | "savings" | "transfer";

export interface Category {
  id: number;
  name: string;
  kind: CategoryKind;
  tx_count: number;
}

export interface Transaction {
  id: number;
  date: string;
  account: string;
  merchant: string;
  raw_text: string;
  amount: number;
  orig_amount: number | null;
  orig_currency: string | null;
  /** what moved on the account, in the account's currency */
  account_amount: number | null;
  account_currency: string;
  /** no exchange rate yet: amount is unconverted */
  fx_pending: boolean;
  tx_type: string;
  category_id: number | null;
  category: string | null;
  category_kind: CategoryKind | null;
  category_source: "rule" | "manual" | null;
  note: string | null;
}

export interface Totals {
  income: number;
  expenses: number;
  savings: number; // net: saved - withdrawn
  saved: number;
  withdrawn: number;
  net: number;
  savings_rate: number | null;
}

export interface Summary {
  month: string; // "2026-W48", "2026-10" or "2026"
  kind: "week" | "month" | "year";
  months_with_data: number;
  previous_months_with_data: number;
  in_progress_until: string | null;
  totals: Totals;
  previous_totals: Totals;
  categories: {
    category: string;
    category_id: number | null;
    amount: number;
    count: number;
    previous: number;
    avg_3m: number | null;
  }[];
  merchants: { merchant: string; category: string; amount: number; count: number }[];
  uncategorized_count: number;
  savings_category_id: number | null;
  withdrawn_for_taxes: number;
}

export interface TrendPoint {
  month: string;
  income?: number;
  expenses: number;
  savings?: number;
}

export interface WeekInfo {
  week: string; // "2026-W48"
  start: string; // Monday
  end: string; // Sunday
}

export interface WeekTrendPoint {
  week: string;
  start: string;
  income?: number;
  expenses: number;
  savings?: number;
}

/** A month (or category) compared with the others; "part" = the 1st up to cutoff_day. */
export interface CompareStats {
  part: number;
  full: number | null; // null while the month is still running
  typical_part: number | null;
  typical_full: number | null;
  min_part: number | null;
  max_part: number | null;
  rank: { pos: number; of: number }; // 1 = highest
  previous: { month: string; part: number; full: number } | null;
  last_year: { month: string; part: number; full: number } | null;
  estimate?: number; // full month, only while it's running
}

export interface Comparison {
  month: string | null;
  in_progress: boolean;
  data_until: string;
  cutoff_day: number;
  days_in_month: number;
  typical_months: string[];
  total: CompareStats;
  income: { part: number; typical_full: number | null };
  months: { month: string; part: number; full: number; complete: boolean }[];
  categories: (CompareStats & {
    category: string;
    category_id: number | null;
    history: { month: string; part: number; full: number }[];
  })[];
  big_payments: { id: number; date: string; merchant: string; category: string; amount: number }[];
}

export interface Recurring {
  key: string;
  merchant: string;
  category: string | null;
  frequency: string;
  interval_days: number;
  amount: number;
  per_event: number;
  monthly_cost: number;
  yearly_cost: number;
  first_date: string;
  last_date: string;
  next_expected: string;
  occurrences: number;
  active: boolean;
  price_change_pct: number | null;
  price_change_date: string | null;
  status: "new" | "known" | "ignored" | "cancelled";
  tags: string[];
  history: { id: number; date: string; amount: number }[];
  mark_id: number | null;
  marked_at: string | null;
  marked_amount: number | null;
  alert: "charged_after_cancel" | "price_changed" | null;
  charges_after_cancel: { date: string; amount: number }[];
}

export interface SavingsDestination {
  key: string;
  label: string;
  desc: string;
  goals: string[];
  put: number;
  took: number;
  net: number;
  n: number;
  renamable: boolean;
}

export interface SavingsWithdrawal {
  id: number;
  date: string;
  amount: number;
  from: string;
  purpose: "taxes" | "other";
  tax_payments: { date: string; merchant: string; amount: number }[];
}

export interface SavingsOverview {
  year: number;
  data_until: string | null;
  totals: { put: number; took: number; net: number; took_taxes: number; took_other: number; net_excl_taxes: number };
  destinations: SavingsDestination[];
  months: { month: string; by: Record<string, { put: number; took: number; n: number }>; put: number; took: number; net: number; took_taxes: number }[];
  withdrawals: SavingsWithdrawal[];
}

export type Company = "alone" | "friends";

export interface Meal {
  id: number;
  date: string;
  merchant: string;
  amount: number;
  repaid: number;
  net: number;
  company: Company | null;
  suggested: Company;
  repayments: { id: number; date: string; merchant: string; amount: number }[];
  candidates: { id: number; date: string; merchant: string; amount: number }[];
}

type NNet = { n: number; net: number };

export interface EatingOverview {
  category: string;
  category_id: number | null;
  data_until: string | null;
  alone_limit: number | null;
  years: number[];
  year: number | null;
  meals: Meal[];
  months: { month: string; alone: NNet; friends: NNet; untagged: NNet; total: NNet; repaid: number }[];
  totals: { all: NNet & { gross: number }; alone: NNet & { gross: number }; friends: NNet & { gross: number }; untagged: NNet & { gross: number }; repaid: number } | null;
}

export interface Rule {
  id: number;
  pattern: string;
  match_type: "contains" | "regex" | "merchant";
  category_id: number;
  category: string;
  priority: number;
  source: "default" | "user";
  /** size of the amount in cents of the main currency (sign ignored): from min (inclusive) to below max */
  amount_min_cents: number | null;
  amount_max_cents: number | null;
}

export interface ImportResult {
  file: string;
  ok: boolean;
  error?: string;
  /** an unknown CSV: the columns have to be set up once */
  needs_mapping?: boolean;
  preview?: CsvPreview;
  account?: string;
  new?: number;
  duplicates?: number;
  skipped?: number;
  date_from?: string;
  date_to?: string;
  currency?: string | null;
  fx_pending?: number;
  fx_error?: string | null;
}

export interface ImportRecord {
  id: number;
  filename: string;
  account: string;
  imported_at: string;
  rows_new: number;
  rows_dup: number;
  rows_skip: number;
  date_from: string | null;
  date_to: string | null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* not json */
    }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return res.json();
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

function qs(params: Record<string, string | number | boolean | null | undefined>) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "" && v !== false) p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

export const api = {
  months: () => request<string[]>("/api/months"),
  summary: (month: string) => request<Summary>(`/api/summary${qs({ month })}`),
  trend: (months = 12, category_id?: number | null, until?: string) =>
    request<TrendPoint[]>(`/api/trend${qs({ months, category_id, until })}`),
  weeks: () => request<WeekInfo[]>("/api/weeks"),
  weekTrend: (weeks = 12, category_id?: number | null, until?: string) =>
    request<WeekTrendPoint[]>(`/api/trend/weeks${qs({ weeks, category_id, until })}`),
  compare: (month?: string) => request<Comparison>(`/api/compare${qs({ month })}`),
  transactions: (f: { month?: string; /* week, month or year */ category_id?: number | null; uncategorized?: boolean; merchant?: string; q?: string }) =>
    request<Transaction[]>(`/api/transactions${qs(f)}`),
  updateTransaction: (id: number, body: { category_id?: number | null; note?: string; remember?: boolean }) =>
    request<{ recategorized: number }>(`/api/transactions/${id}`, json("PATCH", body)),
  bulkCategory: (ids: number[], category_id: number | null) =>
    request<{ updated: number }>("/api/transactions/bulk-category", json("POST", { ids, category_id })),
  categories: () => request<Category[]>("/api/categories"),
  createCategory: (name: string, kind: CategoryKind) => request("/api/categories", json("POST", { name, kind })),
  updateCategory: (id: number, name: string, kind: CategoryKind) => request(`/api/categories/${id}`, json("PUT", { name, kind })),
  deleteCategory: (id: number) => request(`/api/categories/${id}`, { method: "DELETE" }),
  rules: () => request<Rule[]>("/api/rules"),
  createRule: (r: Omit<Rule, "id" | "category" | "source">) => request<{ recategorized: number }>("/api/rules", json("POST", r)),
  deleteRule: (id: number) => request<{ recategorized: number }>(`/api/rules/${id}`, { method: "DELETE" }),
  previewRule: (r: Omit<Rule, "id" | "category" | "source">) =>
    request<{ matches: number; merchants: string[] }>("/api/rules/preview", json("POST", r)),
  recurring: () => request<Recurring[]>("/api/recurring"),
  recurringServices: () => request<RecurringServices>("/api/recurring/services"),
  markRecurring: (r: Recurring, status: Recurring["status"], date?: string) =>
    request("/api/recurring/mark", json("PUT", { merchant: r.merchant, frequency: r.frequency, amount: r.amount, status, mark_id: r.mark_id, date })),
  savings: (year?: number) => request<{ years: number[]; overview: SavingsOverview | null }>(`/api/savings${qs({ year })}`),
  renameSavingsDestination: (key: string, label: string) => request("/api/savings/destination", json("PUT", { key, label })),
  eating: (year?: number) => request<EatingOverview>(`/api/eating${qs({ year })}`),
  setMealCompany: (ids: number[], company: Company | null) => request<{ updated: number }>("/api/eating/company", json("PUT", { ids, company })),
  linkRepayment: (meal_id: number, repayment_id: number) => request("/api/eating/repayments", json("POST", { meal_id, repayment_id })),
  unlinkRepayment: (repayment_id: number) => request(`/api/eating/repayments/${repayment_id}`, { method: "DELETE" }),
  setAloneLimit: (value: number | null) => request("/api/eating/alone-limit", json("PUT", { value })),
  patterns: (year?: number) => request<PatternsOverview>(`/api/patterns${qs({ year })}`),
  dataStatus: () => request<DataStatus[]>("/api/data-status"),
  imports: () => request<ImportRecord[]>("/api/imports"),
  deleteImport: (id: number) => request(`/api/imports/${id}`, { method: "DELETE" }),
  csvPreview: (file: File, opts: { delimiter?: string; header_row?: number; mapping?: CsvMapping }) => {
    const fd = new FormData();
    fd.append("file", file);
    if (opts.delimiter) fd.append("delimiter", opts.delimiter);
    if (opts.header_row !== undefined) fd.append("header_row", String(opts.header_row));
    if (opts.mapping) fd.append("mapping", JSON.stringify(opts.mapping));
    return request<CsvPreview>("/api/import/preview", { method: "POST", body: fd });
  },
  csvFormats: () => request<CsvFormat[]>("/api/import/formats"),
  saveCsvFormat: (file: File, name: string, mapping: CsvMapping) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("name", name);
    fd.append("mapping", JSON.stringify(mapping));
    return request<ImportResult>("/api/import/formats", { method: "POST", body: fd });
  },
  currency: () => request<CurrencyStatus>("/api/currency"),
  setCurrency: (main: string) => request<CurrencyStatus>("/api/currency", json("PUT", { main })),
  updateRates: () => request<CurrencyStatus>("/api/currency/rates", { method: "POST" }),
  resetData: (everything: boolean) => request("/api/reset", json("POST", { confirm: "delete", everything })),
  deleteCsvFormat: (id: number) => request(`/api/import/formats/${id}`, { method: "DELETE" }),
  upload: (files: File[]) => {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    return request<ImportResult[]>("/api/import", { method: "POST", body: fd });
  },
};

export interface DataStatus {
  id: number;
  name: string;
  kind: "bank" | "card";
  last_date: string;
  n: number;
}

export interface IrregularService {
  key: string;
  merchant: string;
  merchants: string[];
  category: string;
  n: number;
  months: number;
  total: number;
  per_month: number;
  typical: number;
  first_date: string;
  last_date: string;
  history: { id: number; date: string; amount: number }[];
}

export interface RecurringServices {
  window_from: string | null;
  window_until: string | null;
  /** keyed by lower-case merchant: spend over the last 12 months */
  services: Record<string, { total: number; n: number }>;
  irregular: IrregularService[];
  digital: { total: number; services: number; irregular_total: number } | null;
}

export interface PatternTx {
  id: number;
  date?: string;
  merchant: string;
  category: string;
  amount: number;
}

export interface PatternsOverview {
  years: number[];
  complete_until: string | null;
  period: { key: string; start: string; end: string; days: number } | null;
  totals: { total: number; per_day: number; everyday: number; everyday_per_day: number; n: number; no_spend_days: number };
  weekdays: { weekday: number; label: string; total: number; days: number; per_day: number; n: number }[];
  weekend: { weekend_per_day: number | null; weekday_per_day: number | null };
  cycle: {
    buckets: { label: string; total: number; days: number; per_day: number }[];
    paydays: string[];
    typical_day: number;
  } | null;
  heatmap: { category: string; per_week: number[]; total: number }[];
  small: {
    limit: number;
    n: number;
    total: number;
    per_month: number;
    n_per_week: number;
    share_of_purchases: number;
    merchants: { merchant: string; n: number; total: number }[];
  };
  top_days: { date: string; weekday: string; total: number; items: PatternTx[]; more: number }[];
  one_offs: { limit: number; total: number; items: PatternTx[] };
  excluded: string[];
}



/** How the columns of another bank's or card's CSV are read (see backend/app/csvmap.py). */
export interface CsvMapping {
  delimiter?: string;
  header_row?: number;
  date_col: number | null;
  date_format: string;
  amount_mode: "signed" | "split";
  amount_col: number | null;
  debit_col: number | null;
  credit_col: number | null;
  out_sign: "negative" | "positive";
  decimal: "." | ",";
  text_cols: number[];
  currency_col: number | null;
  id_col: number | null;
  account_name?: string;
  account_kind?: "bank" | "card";
  /** the account's currency when there is no currency column */
  currency?: string;
}

export interface CsvPreview {
  delimiter: string;
  header_row: number;
  headers: string[];
  signature: string;
  top: string[][];
  rows: string[][];
  row_count: number;
  guess: CsvMapping;
  sample?: { date: string; text: string; merchant: string; amount: number; currency: string }[];
  parsed?: number;
  skipped?: number;
  mapping_error?: string;
}

export interface CsvFormat {
  id: number;
  name: string;
  signature: string;
  created_at: string;
  config: CsvMapping;
}

export interface CurrencyStatus {
  main: string;
  choices: string[];
  currencies: { currency: string; n: number; pending: number }[];
  pending: number;
  rates_until: string | null;
}
