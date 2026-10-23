/**
 * The colours a customer may pick for a material: the ones staff set on it
 * (Materials page, Material.colors), else the process's standard list.
 * The card used to offer the same fixed list for every material, so "Blue
 * ULTEM" could be ordered whatever was in stock (found 2026-10-23: only
 * ULTEM-1010 had colours set on production). Colour never changes the price;
 * it is saved on the quote line and the order item for the factory.
 */
export function materialColors(material: { colors?: string[] | null } | null | undefined, fallback: string[]): string[] {
  const own = tidyColors(material?.colors ?? []);
  return own.length > 0 ? own : fallback;
}

/** Trimmed, first letter capitalised, no blanks or case-insensitive repeats:
 *  "white", " White " and "WHITE" are one colour. */
export function tidyColors(colors: string[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of colors) {
    const c = raw.trim().replace(/\s+/g, ' ');
    if (!c || seen.has(c.toLowerCase())) continue;
    seen.add(c.toLowerCase());
    out.push(c.charAt(0).toUpperCase() + c.slice(1));
  }
  return out;
}
