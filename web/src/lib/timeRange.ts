/**
 * The search's time range and the search state in the URL. Kept free of UI state so
 * the rules are easy to test.
 *
 * A range is a preset ("last 7 days", "2024") or custom days. Presets stay relative
 * in the URL, so a bookmark of "last 7 days" means the last 7 days whenever it is
 * opened; they are resolved to absolute times, in the browser's time zone, only
 * when a search is sent.
 */

/** "7d", "30d", "this-year", "last-year", or a year such as "2023". */
export type Preset = string;

export type TimeRange =
  | { preset: Preset }
  /** Whole days, "2026-03-01"; null leaves that end open. */
  | { from: string | null; to: string | null };

/** A range as absolute times; null leaves that end open. */
export interface Bounds {
  from: Date | null;
  to: Date | null;
}

/** What one search asks for, as kept in the URL. */
export interface SearchState {
  q: string;
  /** The source filter, or null for all sources. */
  source: string | null;
  range: TimeRange | null;
  /** With a range: also show items that have no date. */
  undated: boolean;
  /** The id of the workspace searched, or null for everything. */
  workspace: string | null;
}

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const YEAR = /^\d{4}$/;
/** Earlier years offered as one-click presets, besides this year and last year. */
const EXTRA_YEARS = 2;

/** The presets to offer, newest first. */
export function presets(now: Date): { id: Preset; label: string }[] {
  const year = now.getFullYear();
  return [
    { id: "7d", label: "Last 7 days" },
    { id: "30d", label: "Last 30 days" },
    { id: "this-year", label: "This year" },
    { id: "last-year", label: "Last year" },
    ...Array.from({ length: EXTRA_YEARS }, (_, n) => {
      const id = String(year - 2 - n);
      return { id, label: id };
    }),
  ];
}

function isPreset(id: string): boolean {
  return id === "7d" || id === "30d" || id === "this-year" || id === "last-year" || YEAR.test(id);
}

/** Absolute bounds of `range`, in local time: whole days, `to` inclusive. */
export function resolve(range: TimeRange, now: Date): Bounds {
  if ("preset" in range) {
    const year = now.getFullYear();
    switch (range.preset) {
      case "7d":
        return { from: startOfDay(addDays(now, -6)), to: null };
      case "30d":
        return { from: startOfDay(addDays(now, -29)), to: null };
      case "this-year":
        return { from: new Date(year, 0, 1), to: null };
      case "last-year":
        return wholeYear(year - 1);
      default:
        return wholeYear(Number(range.preset));
    }
  }
  return {
    from: range.from ? startOfDay(day(range.from)) : null,
    to: range.to ? endOfDay(day(range.to)) : null,
  };
}

/** "Last 7 days", "2024", "1 Mar 2026 – 31 Mar 2026", "Since 1 Mar 2026". */
export function rangeLabel(range: TimeRange, now: Date): string {
  if ("preset" in range) {
    return presets(now).find((p) => p.id === range.preset)?.label ?? range.preset;
  }
  const format = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });
  const from = range.from ? format.format(day(range.from)) : null;
  const to = range.to ? format.format(day(range.to)) : null;
  if (from && to) return from === to ? from : `${from} – ${to}`;
  if (from) return `Since ${from}`;
  return `Until ${to ?? ""}`;
}

/** The API's `from` and `to`: local times with their UTC offset. */
export function apiBounds(bounds: Bounds): { from?: string; to?: string } {
  return {
    ...(bounds.from ? { from: isoWithOffset(bounds.from) } : {}),
    ...(bounds.to ? { to: isoWithOffset(bounds.to) } : {}),
  };
}

/**
 * Whether an item with this date passes the range. An item's date is its own, else
 * when it last changed; the 1970 placeholder means it has none.
 */
export function inRange(
  date: string | null | undefined,
  bounds: Bounds | null,
  undated: boolean,
): boolean {
  if (!bounds || (!bounds.from && !bounds.to)) return true;
  const time = date ? new Date(date).getTime() : Number.NaN;
  if (!(time > 0)) return undated;
  return (
    (!bounds.from || time >= bounds.from.getTime()) && (!bounds.to || time <= bounds.to.getTime())
  );
}

/** The search state in `params`; anything malformed is left out. */
export function readState(params: URLSearchParams): SearchState {
  const preset = params.get("range");
  const from = validDay(params.get("from"));
  const to = validDay(params.get("to"));
  let range: TimeRange | null = null;
  if (preset && isPreset(preset)) range = { preset };
  else if (from || to) range = from && to && from > to ? { from: to, to: from } : { from, to };
  return {
    q: params.get("q") ?? "",
    source: params.get("source") || null,
    range,
    undated: range !== null && params.get("undated") === "1",
    workspace: params.get("workspace") || null,
  };
}

/** `state` as URL parameters, without the defaults. */
export function writeState(state: SearchState): URLSearchParams {
  const params = new URLSearchParams();
  if (state.q) params.set("q", state.q);
  if (state.source) params.set("source", state.source);
  if (state.range && "preset" in state.range) params.set("range", state.range.preset);
  else if (state.range) {
    if (state.range.from) params.set("from", state.range.from);
    if (state.range.to) params.set("to", state.range.to);
  }
  if (state.range && state.undated) params.set("undated", "1");
  if (state.workspace) params.set("workspace", state.workspace);
  return params;
}

/** "2026-03-01" for a local date, as a date input shows it. */
export function dayOf(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function validDay(value: string | null): string | null {
  return value && DAY.test(value) && !Number.isNaN(day(value).getTime()) ? value : null;
}

function day(value: string): Date {
  const [y, m, d] = value.split("-").map(Number);
  return new Date(y ?? 0, (m ?? 1) - 1, d ?? 1);
}

function wholeYear(year: number): Bounds {
  return { from: new Date(year, 0, 1), to: endOfDay(new Date(year, 11, 31)) };
}

function startOfDay(date: Date): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate());
}

function endOfDay(date: Date): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate(), 23, 59, 59);
}

function addDays(date: Date, days: number): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);
}

function isoWithOffset(date: Date): string {
  const offset = -date.getTimezoneOffset();
  const sign = offset >= 0 ? "+" : "-";
  const zone = `${sign}${pad(Math.floor(Math.abs(offset) / 60))}:${pad(Math.abs(offset) % 60)}`;
  const time = `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
  return `${dayOf(date)}T${time}${zone}`;
}

function pad(n: number): string {
  return String(n).padStart(2, "0");
}
