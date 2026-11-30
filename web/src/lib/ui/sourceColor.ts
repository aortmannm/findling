/**
 * A colour per source from the eight source tokens (--s1..--s8).
 *
 * Sources get their slot from their place in the list of configured sources,
 * so the first eight never share a colour. A name that isn't in the list
 * (a source seen only in offline results) falls back to a hash of its name.
 */

const PALETTE = ["--s1", "--s2", "--s3", "--s4", "--s5", "--s6", "--s7", "--s8"] as const;

export function sourceColor(name: string, known: readonly string[]): string {
  const index = known.indexOf(name);
  return `var(${PALETTE[(index >= 0 ? index : hash(name)) % PALETTE.length]})`;
}

function hash(name: string): number {
  let h = 0;
  for (const char of name) h = (h * 31 + (char.codePointAt(0) ?? 0)) >>> 0;
  return h;
}
