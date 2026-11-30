/** One way to show dates everywhere: the browser's locale, "27 Aug 2026" style. */

const DATE = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });
const DATE_TIME = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

/** Connectors use the epoch for "no date known"; that is not worth showing. */
function parse(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) || date.getTime() <= 0 ? null : date;
}

/** "27 Aug 2026", or "" when there is no (real) date. */
export function formatDate(iso: string | null | undefined): string {
  const date = parse(iso);
  return date ? DATE.format(date) : "";
}

/** "27 Aug 2026, 14:05", or `fallback` when there is no date. */
export function formatDateTime(iso: string | null | undefined, fallback = ""): string {
  const date = parse(iso);
  return date ? DATE_TIME.format(date) : fallback;
}
