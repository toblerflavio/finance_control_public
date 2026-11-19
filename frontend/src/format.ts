/** The main currency (set once at start-up from the backend); all amounts are shown in it. */
let MAIN_CURRENCY = "CHF";
export const setMainCurrency = (c: string) => {
  MAIN_CURRENCY = c;
};
export const cur = () => MAIN_CURRENCY;

const chf = new Intl.NumberFormat("de-CH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const chf0 = new Intl.NumberFormat("de-CH", { maximumFractionDigits: 0 });

/** 1234.5 -> "1’234.50" */
export const money = (v: number | null | undefined) => (v == null ? "–" : chf.format(v));
/** 1234.5 -> "1’235" (for axes and big figures) */
export const money0 = (v: number) => chf0.format(v);

export const compact = (v: number) => (Math.abs(v) >= 10000 ? `${chf0.format(Math.round(v / 1000))}K` : chf0.format(v));

const monthFmt = new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric" });
const monthShort = new Intl.DateTimeFormat("en-GB", { month: "short" });
const dayFmt = new Intl.DateTimeFormat("de-CH", { day: "2-digit", month: "2-digit", year: "numeric" });

export const monthLabel = (m: string) => monthFmt.format(new Date(`${m}-01T00:00:00`));
export const monthShortLabel = (m: string) => {
  const d = new Date(`${m}-01T00:00:00`);
  return d.getMonth() === 0 ? `${monthShort.format(d)} ${String(d.getFullYear()).slice(2)}` : monthShort.format(d);
};
export const day = (iso: string) => dayFmt.format(new Date(`${iso}T00:00:00`));

export function pctChange(cur: number, prev: number): number | null {
  if (!prev) return null;
  return ((cur - prev) / prev) * 100;
}

/** "2026" -> "2026", "2026-10" -> "October 2026" */
export const periodLabel = (p: string) => (p.length === 4 ? p : monthLabel(p));
