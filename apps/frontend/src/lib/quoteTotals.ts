/**
 * Totals for a staff quote (#374). Mirrors the pricing engine's definitions
 * (apps/backend/app/services/pricing_engine.py):
 *   - margin_price is PER UNIT, and is already inside the unit price;
 *   - marginPercent is a markup on COST (margin / cost), not a share of price.
 * The old totals summed per-unit margins against quantity-inclusive prices
 * (so 5 pcs showed a fifth of the margin), divided by price instead of cost,
 * and ignored that a discount comes straight out of the margin.
 *
 * The money itself is a preview only. The source of truth is
 * apps/backend/app/services/quote_totals.py (compute_quote_group_snapshot),
 * which works in integer paise and rounds half up with Decimal. This file
 * follows its steps in the same order, so the builder shows the same GST as
 * the quote the customer receives:
 *   1. each part's total in paise;
 *   2. plus the custom lines in paise;
 *   3. discount = half_up(gross x pct / 100);
 *   4. discounted = max(gross - discount, 0);
 *   5. tax = half_up(discounted x GST rate).
 * Float rounding (Math.round(n * 100) / 100) drifted from it: for a
 * ₹1,003.25 subtotal it showed GST ₹180.58, the server ₹180.59.
 */
import { GST_RATE, halfUpPaise, halfUpProduct } from '@/lib/money';

export interface TotalsItem {
  quantity: number;
  /** Total for this line (unit price × quantity) */
  finalPrice: number;
  /**
   * The per-unit price the saved quote line carries (what the builder sends
   * as calculatedPrice). When given, the line is built as the server builds
   * it, round(unit × qty, 2), instead of from finalPrice: the engine's
   * finalPrice is the UNROUNDED unit × qty, so for qty > 1 it can be a few
   * paise off what the customer is charged (₹2,402.004 × 5 previewed
   * ₹12,010.02, the server charges ₹12,010.00). It also covers a reopened
   * line, whose finalPrice is set to the unit price.
   */
  unitPrice?: number;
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

const rupees = (paise: number) => paise / 100;

export function computeQuoteTotals(
  items: TotalsItem[],
  customLineTotal: number,
  discountPercent: number,
): QuoteTotals {
  // Steps 1-2: integer paise from here on.
  // quote_totals.py: round(max(unit, 0) * max(qty, 1), 2), then to paise.
  // Unit prices are whole paise here (the store rounds them), so the exact
  // half-up product equals the server's float round on every real price.
  const linePaise = (i: TotalsItem) =>
    i.unitPrice != null
      ? halfUpProduct(Math.max(i.quantity || 1, 1), Math.max(i.unitPrice, 0), 2)
      : halfUpPaise(Math.max(i.finalPrice || 0, 0));
  const partsPaise = items.reduce((s, i) => s + linePaise(i), 0);
  const auto = items.filter((i) => !i.pricedByHand);
  const autoPaise = auto.reduce((s, i) => s + linePaise(i), 0);
  const customPaise = halfUpPaise(Math.max(customLineTotal || 0, 0));
  const grossPaise = partsPaise + customPaise;
  // Steps 3-5.
  const discountPaise = halfUpProduct(grossPaise, discountPercent || 0, -2);
  const discountedPaise = Math.max(grossPaise - discountPaise, 0);
  const taxPaise = halfUpProduct(discountedPaise, GST_RATE);

  // Margin: per-unit margin x quantity, less the discount.
  const partsMarginPaise = auto.reduce(
    (s, i) => s + halfUpProduct(i.quantity || 1, i.marginPerUnit || 0, 2),
    0,
  );
  const marginPaise = partsMarginPaise - discountPaise;
  // A hand price is not cost: counting it as cost showed a 25% markup as 20%.
  const costPaise = autoPaise - partsMarginPaise;
  return {
    subtotal: rupees(grossPaise),
    discount: rupees(discountPaise),
    tax: rupees(taxPaise),
    total: rupees(discountedPaise + taxPaise),
    margin: rupees(marginPaise),
    marginPercent: costPaise > 0 ? (marginPaise / costPaise) * 100 : 0,
    handPricedTotal: rupees(partsPaise - autoPaise),
  };
}
