/**
 * Totals for a staff quote (#374). Mirrors the pricing engine's definitions
 * (apps/backend/app/services/pricing_engine.py):
 *   - margin_price is PER UNIT, and is already inside the unit price;
 *   - marginPercent is a markup on COST (margin / cost), not a share of price.
 * The old totals summed per-unit margins against quantity-inclusive prices
 * (so 5 pcs showed a fifth of the margin), divided by price instead of cost,
 * and ignored that a discount comes straight out of the margin.
 */
import { GST_RATE } from '@/lib/money';

export interface TotalsItem {
  quantity: number;
  /** Total for this line (unit price × quantity) */
  finalPrice: number;
  /** Per-unit margin, as returned by /pricing/calculate */
  marginPerUnit: number;
  /** A price staff typed: no cost split or margin is known for it */
  pricedByHand?: boolean;
}

export interface QuoteTotals {
  /** Parts + custom lines, before discount and tax (margin included) */
  subtotal: number;
  discount: number;
  tax: number;
  total: number;
  /** What the shop keeps after the discount (can go negative) */
  margin: number;
  /** margin as a markup on the automatically priced parts' cost */
  marginPercent: number;
  /** Parts priced by hand, outside the cost breakdown and the margin */
  handPricedTotal: number;
}

const round2 = (n: number) => Math.round(n * 100) / 100;

export function computeQuoteTotals(
  items: TotalsItem[],
  customLineTotal: number,
  discountPercent: number,
): QuoteTotals {
  const partsTotal = round2(items.reduce((s, i) => s + round2(i.finalPrice || 0), 0));
  const auto = items.filter((i) => !i.pricedByHand);
  const autoTotal = round2(auto.reduce((s, i) => s + round2(i.finalPrice || 0), 0));
  const partsMargin = auto.reduce((s, i) => s + (i.marginPerUnit || 0) * (i.quantity || 1), 0);
  const customTotal = round2(customLineTotal || 0);
  const subtotal = round2(partsTotal + customTotal);
  const discount = round2(subtotal * ((discountPercent || 0) / 100));
  const afterDiscount = round2(subtotal - discount);
  const tax = round2(afterDiscount * GST_RATE);
  const margin = partsMargin - discount;
  // A hand price is not cost: counting it as cost showed a 25% markup as 20%.
  const cost = autoTotal - partsMargin;
  return {
    subtotal,
    discount,
    tax,
    total: round2(afterDiscount + tax),
    margin: round2(margin),
    marginPercent: cost > 0 ? (margin / cost) * 100 : 0,
    handPricedTotal: round2(partsTotal - autoTotal),
  };
}
