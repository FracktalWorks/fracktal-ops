/**
 * Where a quote line's price came from, as POST /api/quotes/ expects it in
 * configJson.priceSource: 'manual' when staff typed it, 'slice' otherwise.
 * A typed ₹0 is still a typed price (#604): only null/undefined means none,
 * matching the builder's own `overridePrice != null` checks.
 */
export function priceSourceFor(overridePrice: number | null | undefined): 'manual' | 'slice' {
  return overridePrice != null ? 'manual' : 'slice';
}
