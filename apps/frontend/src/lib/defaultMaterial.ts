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
