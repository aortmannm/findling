/**
 * A keyword index small enough for a phone: a sorted word list and typed arrays, which
 * IndexedDB stores and loads as they are. Words match exactly, as a prefix or with small
 * typos, and are scored per field with BM25+.
 *
 * An index can be searched together with a second, small one that holds recent changes,
 * so a change never means building everything again.
 */

/** Title, text, tags: how much a match in each counts. */
const BOOSTS = [3, 1, 1];
const PREFIX_WEIGHT = 0.375;
const FUZZY_WEIGHT = 0.45;
/** Typos allowed, as a share of the word's length. */
const FUZZY = 0.15;
const MAX_TYPOS = 6;
const K = 1.2;
const B = 0.7;
const D = 0.5;

interface Field {
  /** Postings of word `t` are at `starts[t]` up to `starts[t + 1]`. */
  starts: Uint32Array;
  docs: Uint32Array;
  counts: Uint8Array;
  /** Different words per document, and their sum. */
  lengths: Uint32Array;
  total: number;
}

export interface TextIndex {
  size: number;
  /** All words, sorted, one per line: a single string loads much faster than an array. */
  words: string;
  fields: Field[];
}

export function tokenize(text: string): string[] {
  return text
    .toLowerCase()
    .split(/[\n\r\p{Z}\p{P}]+/u)
    .filter(Boolean);
}

/** A typed array that grows as values are added. */
class Growing<T extends Uint32Array | Uint8Array> {
  data: T;
  length = 0;
  readonly #make: (size: number) => T;
  constructor(make: (size: number) => T) {
    this.#make = make;
    this.data = make(1024);
  }
  reserve(size: number): void {
    if (size <= this.data.length) return;
    const larger = this.#make(Math.max(size, this.data.length * 2));
    larger.set(this.data);
    this.data = larger;
  }
  push(value: number): void {
    this.reserve(this.length + 1);
    this.data[this.length++] = value;
  }
}

const uint32 = (size: number): Uint32Array => new Uint32Array(size);
const uint8 = (size: number): Uint8Array => new Uint8Array(size);

class FieldBuilder {
  readonly words = new Growing(uint32);
  readonly counts = new Growing(uint8);
  readonly lengths = new Growing(uint32);
  /** Per word: 1 + where its latest posting is. */
  readonly #latest = new Growing(uint32);

  add(ids: number[]): void {
    const start = this.words.length;
    for (const id of ids) {
      this.#latest.reserve(id + 1);
      const at = this.#latest.data[id] ?? 0;
      if (at > start) {
        const count = this.counts.data[at - 1] ?? 0;
        if (count < 255) this.counts.data[at - 1] = count + 1;
      } else {
        this.words.push(id);
        this.counts.push(1);
        this.#latest.data[id] = this.words.length;
      }
    }
    this.lengths.push(this.words.length - start);
  }

  /** Postings regrouped from "by document" to "by word"; `rank` is a word's sorted place. */
  finish(rank: Uint32Array): Field {
    const total = this.words.length;
    const starts = new Uint32Array(rank.length + 1);
    const place = (i: number): number => rank[this.words.data[i] ?? 0] ?? 0;
    for (let i = 0; i < total; i++) {
      const next = place(i) + 1;
      starts[next] = (starts[next] ?? 0) + 1;
    }
    for (let t = 0; t < rank.length; t++) starts[t + 1] = (starts[t + 1] ?? 0) + (starts[t] ?? 0);
    const free = starts.slice();
    const docs = new Uint32Array(total);
    const counts = new Uint8Array(total);
    let i = 0;
    for (let doc = 0; doc < this.lengths.length; doc++) {
      for (const end = i + (this.lengths.data[doc] ?? 0); i < end; i++) {
        const word = place(i);
        const at = free[word] ?? 0;
        free[word] = at + 1;
        docs[at] = doc;
        counts[at] = this.counts.data[i] ?? 0;
      }
    }
    return {
      starts,
      docs,
      counts,
      lengths: this.lengths.data.slice(0, this.lengths.length),
      total,
    };
  }
}

export class IndexBuilder {
  readonly #ids = new Map<string, number>();
  readonly #fields = BOOSTS.map(() => new FieldBuilder());
  #size = 0;

  /** Documents are numbered in the order they are added. */
  add(title: string, text: string, tags: string[]): void {
    this.#size++;
    [title, text, tags.join(" ")].forEach((value, f) => {
      this.#fields[f]?.add(tokenize(value).map((word) => this.#id(word)));
    });
  }

  finish(): TextIndex {
    const words = [...this.#ids.keys()].sort();
    const rank = new Uint32Array(words.length);
    words.forEach((word, place) => {
      rank[this.#ids.get(word) ?? 0] = place;
    });
    return {
      size: this.#size,
      words: words.join("\n"),
      fields: this.#fields.map((field) => field.finish(rank)),
    };
  }

  #id(word: string): number {
    let id = this.#ids.get(word);
    if (id === undefined) {
      id = this.#ids.size;
      this.#ids.set(word, id);
    }
    return id;
  }
}

/** An index ready to search. */
export interface Searchable {
  index: TextIndex;
  words: string[];
}

export function open(index: TextIndex): Searchable {
  return { index, words: index.words ? index.words.split("\n") : [] };
}

/**
 * Every document's score, one array per part; 0 means no match. With "all", a document
 * must match every word of the query, otherwise any.
 */
export function score(parts: Searchable[], query: string, match: "all" | "any"): Float64Array[] {
  let combined: Float64Array[] | undefined;
  for (const word of tokenize(query)) {
    const scores = scoreWord(parts, word);
    if (!combined) {
      combined = scores;
      continue;
    }
    combined.forEach((sums, p) => {
      const added = scores[p];
      if (!added) return;
      for (let doc = 0; doc < sums.length; doc++) {
        const [a, b] = [sums[doc] ?? 0, added[doc] ?? 0];
        sums[doc] = match === "all" && (a === 0 || b === 0) ? 0 : a + b;
      }
    });
  }
  return combined ?? parts.map((part) => new Float64Array(part.index.size));
}

function scoreWord(parts: Searchable[], word: string): Float64Array[] {
  const scores = parts.map((part) => new Float64Array(part.index.size));
  const documents = parts.reduce((sum, part) => sum + part.index.size, 0);
  // The same word can be in several parts; how rare it is counts over all of them.
  const similar = new Map<string, { weight: number; places: number[] }>();
  parts.forEach((part, p) => {
    for (const [place, weight] of similarWords(part.words, word)) {
      const found = part.words[place] ?? "";
      const entry = similar.get(found) ?? { weight, places: parts.map(() => -1) };
      entry.places[p] = place;
      similar.set(found, entry);
    }
  });
  BOOSTS.forEach((boost, f) => {
    const total = parts.reduce((sum, part) => sum + (part.index.fields[f]?.total ?? 0), 0);
    const average = total / documents || 1;
    for (const { weight, places } of similar.values()) {
      const ranges = parts.map((part, p) => {
        const starts = part.index.fields[f]?.starts;
        const place = places[p] ?? -1;
        return place < 0 || !starts ? [0, 0] : [starts[place] ?? 0, starts[place + 1] ?? 0];
      });
      const matching = ranges.reduce((sum, [from = 0, to = 0]) => sum + to - from, 0);
      if (matching === 0) continue;
      const rarity = Math.log(1 + (documents - matching + 0.5) / (matching + 0.5));
      parts.forEach((part, p) => {
        const field = part.index.fields[f];
        const sums = scores[p];
        if (!field || !sums) return;
        const [from = 0, to = 0] = ranges[p] ?? [];
        for (let i = from; i < to; i++) {
          const doc = field.docs[i] ?? 0;
          const count = field.counts[i] ?? 0;
          const length = (field.lengths[doc] ?? 0) / average;
          const strength = D + (count * (K + 1)) / (count + K * (1 - B + B * length));
          sums[doc] = (sums[doc] ?? 0) + weight * boost * rarity * strength;
        }
      });
    }
  });
  return scores;
}

/** Places of the words that match `word`, with how much such a match counts. */
function similarWords(words: string[], word: string): Map<number, number> {
  const found = new Map<number, number>();
  for (let i = firstAtLeast(words, word); words[i]?.startsWith(word); i++) {
    const { length } = words[i] as string;
    const extra = length - word.length;
    found.set(i, extra === 0 ? 1 : (PREFIX_WEIGHT * length) / (length + 0.3 * extra));
  }
  const typos = Math.min(MAX_TYPOS, Math.round(word.length * FUZZY));
  if (typos === 0) return found;
  words.forEach((other, i) => {
    if (Math.abs(other.length - word.length) > typos || found.has(i)) return;
    const distance = editDistance(word, other, typos);
    if (distance <= typos) found.set(i, (FUZZY_WEIGHT * other.length) / (other.length + distance));
  });
  return found;
}

function firstAtLeast(words: string[], word: string): number {
  let low = 0;
  let high = words.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if ((words[middle] as string) < word) low = middle + 1;
    else high = middle;
  }
  return low;
}

let row = new Uint16Array(64);

/** Levenshtein distance, given up (as `max + 1`) once it can't be `max` or less. */
function editDistance(a: string, b: string, max: number): number {
  if (row.length <= b.length) row = new Uint16Array(b.length * 2);
  for (let j = 0; j <= b.length; j++) row[j] = j;
  for (let i = 1; i <= a.length; i++) {
    let diagonal = i - 1;
    let best = i;
    row[0] = i;
    for (let j = 1; j <= b.length; j++) {
      const above = row[j] ?? 0;
      const same = a.charCodeAt(i - 1) === b.charCodeAt(j - 1);
      const value = Math.min(above + 1, (row[j - 1] ?? 0) + 1, diagonal + (same ? 0 : 1));
      row[j] = value;
      diagonal = above;
      if (value < best) best = value;
    }
    if (best > max) return max + 1;
  }
  return row[b.length] ?? 0;
}
