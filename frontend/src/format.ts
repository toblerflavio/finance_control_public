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

/** Weeks run Monday to Sunday (ISO weeks), same as WEEK_START in backend/app/analytics.py. */
const WEEK_START_OFFSET = 0; // days after Monday

/** First day (Monday) of a week: "2026-W48" -> 2026-11-23 */
export function weekStart(week: string): Date {
  const [y, w] = week.split("-W").map(Number);
  const jan4 = new Date(y, 0, 4); // always in ISO week 1
  const monday1 = new Date(y, 0, 4 - ((jan4.getDay() + 6) % 7));
  return new Date(monday1.getFullYear(), monday1.getMonth(), monday1.getDate() + (w - 1) * 7 + WEEK_START_OFFSET);
}

/** The week a day belongs to: Wednesday 25.11.2026 -> "2026-W48" (the week that started Monday 23.11.) */
export function weekOf(d: Date): string {
  const start = new Date(d.getFullYear(), d.getMonth(), d.getDate() - (((d.getDay() + 6) % 7) - WEEK_START_OFFSET + 7) % 7);
  // ISO week of that first day: the week's Thursday decides the year
  const thu = new Date(start.getFullYear(), start.getMonth(), start.getDate() + 3 - ((start.getDay() + 6) % 7));
  const dayOfYear = (Date.UTC(thu.getFullYear(), thu.getMonth(), thu.getDate()) - Date.UTC(thu.getFullYear(), 0, 1)) / 86400000;
  return `${thu.getFullYear()}-W${String(Math.floor(dayOfYear / 7) + 1).padStart(2, "0")}`;
}

/** The last complete week before today's: on Thursday 3.12.2026 -> "2026-W48" (Monday 23.11.–Sunday 29.11.) */
export function lastWeek(today = new Date()): string {
  return weekOf(new Date(today.getFullYear(), today.getMonth(), today.getDate() - 7));
}

const dm = new Intl.DateTimeFormat("de-CH", { day: "numeric", month: "numeric" });

/** "2026-W48" -> "Week 48 · 23.11.–29.11.2026" */
export function weekLabel(week: string, short = false): string {
  const start = weekStart(week);
  const end = new Date(start.getFullYear(), start.getMonth(), start.getDate() + 6);
  const num = Number(week.split("-W")[1]);
  if (short) return `${dm.format(start)}`;
  return `Week ${num} · ${dm.format(start)}–${dm.format(end)}${end.getFullYear()}`;
}

/** "2026" -> "2026", "2026-10" -> "October 2026", "2026-W48" -> "Week 48 · 23.11.–29.11.2026" */
export const periodLabel = (p: string) => (p.includes("-W") ? weekLabel(p) : p.length === 4 ? p : monthLabel(p));
