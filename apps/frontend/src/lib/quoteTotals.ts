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

/**
 * Customer quote grouping and totals (#491).
 *
 * Quotes are grouped by shipment:
 *   1. quoteGroupId when present (multi-part staff quote, #298)
 *   2. order id when present (order-backed quote lines)
 *   3. line id (legacy independent quote)
 *
 * For each shipment/group:
 *   - Subtotal = sum(calculatedPrice * quantity)
 *   - Shipping = order deliveryCost (authoritative for orders) or max line shippingPrice (added once, never multiplied by line count)
 *   - Tax = rounded GST on subtotal (for orders) or sum of line taxes
 *   - Total = subtotal + tax + shipping
 */

export interface CustomerQuoteLineItem {
  id: string;
  quoteGroupId?: string | null;
  orderId?: string | null;
  status: 'sent' | 'accepted' | 'rejected';
  quantity: number;
  color?: string;
  calculatedPrice: number;
  taxAmount: number;
  shippingPrice: number;
  folderPath?: string;
  fileName?: string;
  createdAt: string;
  expiresAt?: string;
  material?: { id: string; name: string };
  process?: { id: string; name: string };
  order?: {
    id: string;
    orderNumber: string;
    status: string;
    deliveryCost?: number | null;
  } | null;
}

export interface CustomerQuoteGroup {
  id: string;
  quoteGroupId?: string | null;
  orderId?: string | null;
  status: 'sent' | 'accepted' | 'rejected' | 'expired';
  originalStatus: 'sent' | 'accepted' | 'rejected';
  isExpired: boolean;
  lines: CustomerQuoteLineItem[];
  subtotal: number;
  taxAmount: number;
  shippingPrice: number;
  total: number;
  fileName: string;
  createdAt: string;
  expiresAt?: string;
  order?: CustomerQuoteLineItem['order'];
}

export function computeGroupShipping(lines: CustomerQuoteLineItem[]): number {
  const orderWithDelivery = lines.find((l) => l.order?.deliveryCost != null);
  if (orderWithDelivery?.order?.deliveryCost != null) {
    return Number(orderWithDelivery.order.deliveryCost) || 0;
  }
  return Math.max(0, ...lines.map((l) => Number(l.shippingPrice) || 0));
}

export function computeGroupTax(lines: CustomerQuoteLineItem[], subtotal: number): number {
  const orderWithDelivery = lines.find((l) => l.order?.deliveryCost != null);
  if (orderWithDelivery?.order?.deliveryCost != null) {
    return round2(subtotal * GST_RATE);
  }
  return round2(lines.reduce((s, l) => s + (Number(l.taxAmount) || 0), 0));
}

export function groupCustomerQuotes(quotes: CustomerQuoteLineItem[]): CustomerQuoteGroup[] {
  const groupsMap = new Map<string, CustomerQuoteLineItem[]>();

  for (const q of quotes) {
    let key: string;
    if (q.quoteGroupId) {
      key = `quote:${q.quoteGroupId}`;
    } else if (q.order?.id || q.orderId) {
      key = `order:${q.order?.id || q.orderId}`;
    } else {
      key = `line:${q.id}`;
    }

    const existing = groupsMap.get(key);
    if (existing) {
      existing.push(q);
    } else {
      groupsMap.set(key, [q]);
    }
  }

  const groups: CustomerQuoteGroup[] = [];

  for (const [, lines] of groupsMap.entries()) {
    const first = lines[0];
    const isExpired = first.expiresAt ? new Date(first.expiresAt) < new Date() : false;
    const status: 'sent' | 'accepted' | 'rejected' | 'expired' =
      isExpired && first.status === 'sent' ? 'expired' : first.status;

    const subtotal = round2(
      lines.reduce((s, l) => s + (Number(l.calculatedPrice) || 0) * (Number(l.quantity) || 1), 0),
    );
    const shippingPrice = computeGroupShipping(lines);
    const taxAmount = computeGroupTax(lines, subtotal);
    const total = round2(subtotal + taxAmount + shippingPrice);

    const id = first.quoteGroupId || first.order?.id || first.orderId || first.id;
    const fileName =
      lines.length > 1
        ? (first.fileName?.startsWith('Project (') ? first.fileName : `Project (${lines.length} files)`)
        : (first.fileName || 'Part Model');

    groups.push({
      id,
      quoteGroupId: first.quoteGroupId,
      orderId: first.order?.id || first.orderId,
      status,
      originalStatus: first.status,
      isExpired,
      lines,
      subtotal,
      taxAmount,
      shippingPrice,
      total,
      fileName,
      createdAt: first.createdAt,
      expiresAt: first.expiresAt,
      order: first.order,
    });
  }

  return groups;
}

export function computeActiveQuoteValue(groups: CustomerQuoteGroup[]): number {
  return round2(
    groups.reduce((sum, g) => {
      if (g.originalStatus === 'rejected' || (g.originalStatus === 'sent' && g.isExpired)) {
        return sum;
      }
      return sum + g.total;
    }, 0),
  );
}
