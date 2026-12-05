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

const safeNumber = (val: number | null | undefined, fallback = 0): number =>
  typeof val === 'number' && Number.isFinite(val) ? val : fallback;

/**
 * Line subtotal for one quote line: per-unit calculatedPrice × quantity.
 * Missing, zero, or non-finite quantities fall back to 1 unit.
 */
export function computeQuoteLineSubtotal(
  calculatedPrice: number | null | undefined,
  quantity: number | null | undefined,
): number {
  const unit = safeNumber(calculatedPrice, 0);
  const rawQty = safeNumber(quantity, 1);
  const qty = rawQty > 0 ? rawQty : 1;
  return round2(unit * qty);
}

/**
 * Line total for one quote line: (calculatedPrice × quantity) + taxAmount + shippingPrice.
 */
export function computeQuoteLineTotal(item: {
  calculatedPrice?: number | null;
  quantity?: number | null;
  taxAmount?: number | null;
  shippingPrice?: number | null;
}): number {
  const lineSubtotal = computeQuoteLineSubtotal(item.calculatedPrice, item.quantity);
  const tax = safeNumber(item.taxAmount, 0);
  const shipping = safeNumber(item.shippingPrice, 0);
  return round2(lineSubtotal + tax + shipping);
}

export function computeQuoteTotals(
  items: TotalsItem[],
  customLineTotal: number,
  discountPercent: number,
): QuoteTotals {
  const partsTotal = items.reduce((s, i) => s + (i.finalPrice || 0), 0);
  const auto = items.filter((i) => !i.pricedByHand);
  const autoTotal = auto.reduce((s, i) => s + (i.finalPrice || 0), 0);
  const partsMargin = auto.reduce((s, i) => s + (i.marginPerUnit || 0) * (i.quantity || 1), 0);
  const subtotal = partsTotal + (customLineTotal || 0);
  const discount = subtotal * ((discountPercent || 0) / 100);
  const afterDiscount = subtotal - discount;
  const tax = afterDiscount * GST_RATE;
  const margin = partsMargin - discount;
  // A hand price is not cost: counting it as cost showed a 25% markup as 20%.
  const cost = autoTotal - partsMargin;
  return {
    subtotal: round2(subtotal),
    discount: round2(discount),
    tax: round2(tax),
    total: round2(afterDiscount + tax),
    margin: round2(margin),
    marginPercent: cost > 0 ? (margin / cost) * 100 : 0,
    handPricedTotal: round2(partsTotal - autoTotal),
  };
}
