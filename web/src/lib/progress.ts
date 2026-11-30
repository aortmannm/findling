/** Words for a running sync's progress, as /api/v1/status reports it. */

export interface SyncProgress {
  mode: string;
  done: number;
  total: number | null;
  rate_per_minute: number;
  eta_seconds: number | null;
}

/** "under a minute", "about 11 min", "about 2 h 5 min". */
export function formatEta(seconds: number): string {
  if (seconds < 60) return "under a minute";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `about ${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest === 0 ? `about ${hours} h` : `about ${hours} h ${rest} min`;
}

/** "1,240 of 2,318 · 85/min · about 11 min left", or "1,240 done · 85/min" without a total. */
export function progressLine(p: SyncProgress): string {
  const parts = [
    p.total === null
      ? `${p.done.toLocaleString()} done`
      : `${Math.min(p.done, p.total).toLocaleString()} of ${p.total.toLocaleString()}`,
  ];
  if (p.rate_per_minute > 0) parts.push(`${Math.round(p.rate_per_minute).toLocaleString()}/min`);
  if (p.eta_seconds !== null) parts.push(`${formatEta(p.eta_seconds)} left`);
  return parts.join(" · ");
}

/** Whole percent done, or null when the total is unknown. */
export function percentDone(p: SyncProgress): number | null {
  if (p.total === null || p.total <= 0) return null;
  return Math.min(100, Math.floor((p.done / p.total) * 100));
}
