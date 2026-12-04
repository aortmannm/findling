/**
 * Invented demo data for the README screenshots: no real names, mail, hosts or
 * documents. Typed against the client's own API types, so a changed API shape
 * fails `npm run check` instead of producing a wrong picture.
 */
import type { Hit, SearchResult } from "#lib/api.ts";
import type { Status, StatusSource } from "#lib/app.svelte.ts";
import type { Cited } from "#lib/ask.ts";
import type { Me } from "#lib/http.ts";

function source(name: string, type: string, label: string): StatusSource {
  return {
    name,
    type,
    label,
    saved: false,
    enabled: true,
    error: null,
    has_originals: false,
    progress: null,
    last_sync: "2026-03-02T08:00:00Z",
    last_error: null,
    owner: "demo",
    visibility: "everyone",
    shared_with: [],
    can_manage: true,
    pinned: false,
  };
}

export const status: Status = {
  ask: true,
  load_errors: [],
  sources: [
    source("paperless", "paperless", "Paperless"),
    source("nextcloud", "nextcloud", "Nextcloud"),
    source("mail", "imap", "Mail"),
    source("mealie", "mealie", "Mealie"),
    source("homeassistant", "homeassistant", "Home Assistant"),
    source("immich", "immich", "Immich"),
  ],
};

export const me: Me = {
  username: "demo",
  role: "admin",
  totp_enabled: true,
  must_enroll: false,
  via: "session",
};

function hit(
  source: string,
  id: string,
  title: string,
  snippet: string,
  type: { kind: string; label: string; file?: string; doc?: string },
  date: string,
): Hit {
  return {
    source,
    id,
    kind: type.kind,
    type_label: type.label,
    file_type: type.file ?? null,
    doc_type: type.doc ?? null,
    title,
    snippet,
    url: `https://${source}.example.com/items/${id}`,
    updated: `${date}T09:00:00Z`,
    date: `${date}T00:00:00Z`,
    score: 1,
  };
}

const pdf = (doc: string) => ({ kind: "document", label: "PDF", file: "PDF", doc });

/** "contract" finds German and English items alike: the cross-language search. */
const hits: Hit[] = [
  hit(
    "paperless",
    "214",
    "Kaufvertrag Lastenrad „Fjord“",
    "Der <mark>Vertrag</mark> über den Kauf eines Lastenrads wird zwischen Erika Musterfrau und Radhaus Beispiel geschlossen. Der Kaufpreis beträgt 1.234,56 EUR.",
    pdf("Contract"),
    "2021-08-17",
  ),
  hit(
    "nextcloud",
    "lease-example-lane-42",
    "Lease agreement – Garden plot 7, Example Lane.pdf",
    "This <mark>lease</mark> for garden plot 7 starts on 1 March. The tenant pays the yearly fee by 15 March to the club account given below.",
    { kind: "file", label: "PDF", file: "PDF" },
    "2020-02-11",
  ),
  hit(
    "paperless",
    "187",
    "Pachtvertrag Kleingarten Parzelle 7",
    "Zwischen dem Gartenverein Beispiel e.V. (Verpächter) und Erika Musterfrau (Pächterin) wird folgender <mark>Pachtvertrag</mark> geschlossen …",
    pdf("Contract"),
    "2020-02-10",
  ),
  hit(
    "mail",
    "inbox-5521",
    "Welcome aboard: your Example Rowing Club membership",
    "Thank you for joining Example Rowing Club. Your membership <mark>contract</mark> and the first quarterly fee are listed below.",
    { kind: "mail", label: "E-mail" },
    "2021-03-30",
  ),
  hit(
    "mealie",
    "lemon-pasta",
    "Contract dinner: lemon pasta",
    "Pasta for six, made for the <mark>contract</mark> signing party. Zest two lemons, then toss with butter and parmesan.",
    { kind: "recipe", label: "Recipe" },
    "2019-06-22",
  ),
  hit(
    "paperless",
    "96",
    "Wartungsvertrag Kuckucksuhr",
    "Der <mark>Wartungsvertrag</mark> umfasst das jährliche Ölen des Uhrwerks und das Nachstimmen des Kuckucks.",
    pdf("Contract"),
    "2018-10-05",
  ),
  hit(
    "nextcloud",
    "magazine-subscription",
    "Kündigung Abo Beispiel-Gartenwelt.docx",
    "Hiermit kündige ich meinen <mark>Abovertrag</mark> für die Zeitschrift „Beispiel-Gartenwelt“ zum nächstmöglichen Zeitpunkt.",
    { kind: "file", label: "Word", file: "Word" },
    "2019-01-14",
  ),
];

/** One page of results for any query, filtered by source like the server does. */
export function search(query: string, sources: string[]): SearchResult {
  const shown = sources.length ? hits.filter((h) => sources.includes(h.source)) : hits;
  const totals: Record<string, number> = {};
  for (const name of status.sources.map((s) => s.name)) totals[name] = 0;
  for (const h of hits) totals[h.source] = (totals[h.source] ?? 0) + 1;
  return {
    query,
    took_ms: 31,
    hits: shown,
    has_more: false,
    totals,
    total: shown.length,
    total_is_lower_bound: false,
  };
}

const cited: Cited[] = [
  {
    number: 1,
    title: "Pachtvertrag Kleingarten Parzelle 7",
    source: "paperless",
    url: hits[2]?.url ?? null,
  },
  {
    number: 2,
    title: "Lease agreement – Garden plot 7, Example Lane.pdf",
    source: "nextcloud",
    url: hits[1]?.url ?? null,
  },
];

/** The "Ask" stream: sources first, then the text in pieces (NDJSON). */
export const answer: string = [
  { sources: cited },
  { text: "The garden lease started on 1 March 2020 [1]. " },
  { text: "The yearly fee is due by 15 March [2], " },
  { text: "and the notice period is six months [1]." },
  { done: true },
]
  .map((event) => JSON.stringify(event))
  .join("\n");
