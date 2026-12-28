/**
 * The material a new part starts on: the cheapest one per gram, so a
 * customer who clicks straight through is quoted the everyday material, not
 * whichever row the API happened to list first (on production that was
 * ULTEM-1010 at Rs 220/g; PLA is Rs 8/g). Driven by the admin's own prices,
 * not a hard-coded name. Ties go alphabetically; a material without a price
 * comes last.
 */
export function defaultMaterial<T extends { name: string; pricePerGram?: number | null }>(materials: T[]): T {
  const price = (m: T) => (typeof m.pricePerGram === 'number' && m.pricePerGram > 0 ? m.pricePerGram : Infinity);
  return [...materials].sort((a, b) => price(a) - price(b) || a.name.trim().localeCompare(b.name.trim()))[0];
}

/**
 * The material a staff quote's part starts on: defaultMaterial() of the
 * active FDM materials only. Staff see inactive materials too, and an
 * inactive or non-FDM default made every new part's price fail with a 400
 * (Metorite 1559). Undefined when there is none.
 */
export function defaultQuoteMaterial<
  T extends { name: string; pricePerGram?: number | null; isActive?: boolean; family?: string | null },
>(materials: T[]): T | undefined {
  const usable = materials.filter((m) => m.isActive !== false && (m.family || 'fdm').toLowerCase() === 'fdm');
  return usable.length > 0 ? defaultMaterial(usable) : undefined;
}
