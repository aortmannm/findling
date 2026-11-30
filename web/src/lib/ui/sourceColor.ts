/** A stable colour per source name, from the five source tokens. */

const PALETTE = ["--s1", "--s2", "--s3", "--s4", "--s5"] as const;

export function sourceColor(name: string): string {
  let hash = 0;
  for (const char of name) hash = (hash * 31 + (char.codePointAt(0) ?? 0)) >>> 0;
  return `var(${PALETTE[hash % PALETTE.length]})`;
}
