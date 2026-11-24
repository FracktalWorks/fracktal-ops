import { describe, it, expect } from 'vitest';
import { computeQuoteTotals } from '../quoteTotals';

// One part, engine numbers: cost 100/unit, 30% markup -> margin 30/unit, unit price 130.
const part = (quantity: number) => ({ quantity, finalPrice: 130 * quantity, marginPerUnit: 30 });

describe('computeQuoteTotals (#374)', () => {
  it('counts margin for every unit, not once per line', () => {
    const t = computeQuoteTotals([part(5)], 0, 0);
    expect(t.subtotal).toBe(650);
    expect(t.margin).toBe(150); // 30 x 5 -- the old total showed 30
  });

  it("reports margin as a markup on cost, the same % each part shows", () => {
    expect(computeQuoteTotals([part(5)], 0, 0).marginPercent).toBeCloseTo(30);
    expect(computeQuoteTotals([part(1), part(3)], 0, 0).marginPercent).toBeCloseTo(30);
  });

  it('takes a discount out of the margin, and the total adds up', () => {
    const t = computeQuoteTotals([part(5)], 0, 10); // 65 off
    expect(t.discount).toBe(65);
    expect(t.margin).toBe(85);
    expect(t.tax).toBeCloseTo(585 * 0.18);
    expect(t.total).toBeCloseTo(585 * 1.18);
    expect(t.subtotal - t.discount + t.tax).toBeCloseTo(t.total);
  });

  it('shows a loss when the discount exceeds the margin', () => {
    expect(computeQuoteTotals([part(1)], 0, 50).margin).toBeLessThan(0);
  });

  // FW-1A139B59292 (2026-10-26): 3 sliced parts (₹5,732.98, margin ₹1,146.59
  // on ₹4,586.39 cost) and ratata.stl priced by hand at ₹1,233. The hand
  // price was counted as cost, so a 25% markup read "20% on cost".
  it('keeps a hand price out of the cost and the margin', () => {
    const t = computeQuoteTotals([
      { quantity: 1, finalPrice: 5732.98, marginPerUnit: 1146.59 },
      { quantity: 1, finalPrice: 1233, marginPerUnit: 0, pricedByHand: true },
    ], 0, 0);
    expect(t.subtotal).toBe(6965.98);
    expect(t.margin).toBe(1146.59);
    expect(t.marginPercent).toBeCloseTo(25, 1);
    expect(t.handPricedTotal).toBe(1233);
  });

  it('custom lines count toward the total but not the parts margin', () => {
    const t = computeQuoteTotals([part(1)], 70, 0);
    expect(t.subtotal).toBe(200);
    expect(t.margin).toBe(30);
  });
});

import {
  groupCustomerQuotes,
  computeGroupShipping,
  computeGroupTax,
  computeActiveQuoteValue,
  CustomerQuoteLineItem,
} from '../quoteTotals';

describe('Customer Quote Grouping & Totals (#491)', () => {
  const line = (override: Partial<CustomerQuoteLineItem>): CustomerQuoteLineItem => ({
    id: 'l-1',
    status: 'sent',
    quantity: 1,
    calculatedPrice: 100,
    taxAmount: 18,
    shippingPrice: 40,
    createdAt: new Date().toISOString(),
    ...override,
  });

  it('four lines in one quoteGroupId with ₹40 shipping each result in ₹40 total shipping, not ₹160', () => {
    const lines = [
      line({ id: 'l1', quoteGroupId: 'gid-1', calculatedPrice: 100, quantity: 1, taxAmount: 18, shippingPrice: 40 }),
      line({ id: 'l2', quoteGroupId: 'gid-1', calculatedPrice: 100, quantity: 1, taxAmount: 18, shippingPrice: 40 }),
      line({ id: 'l3', quoteGroupId: 'gid-1', calculatedPrice: 100, quantity: 1, taxAmount: 18, shippingPrice: 40 }),
      line({ id: 'l4', quoteGroupId: 'gid-1', calculatedPrice: 100, quantity: 1, taxAmount: 18, shippingPrice: 40 }),
    ];

    expect(computeGroupShipping(lines)).toBe(40);

    const groups = groupCustomerQuotes(lines);
    expect(groups).toHaveLength(1);
    const g = groups[0];
    expect(g.shippingPrice).toBe(40);
    expect(g.subtotal).toBe(400);
    expect(g.taxAmount).toBe(72);
    expect(g.total).toBe(512); // 400 + 72 + 40, not 400 + 72 + 160 = 632
  });

  it('the aggregate Active Quote Value uses the group shipping once', () => {
    const lines = [
      line({ id: 'l1', quoteGroupId: 'gid-1', calculatedPrice: 100, quantity: 1, taxAmount: 18, shippingPrice: 40 }),
      line({ id: 'l2', quoteGroupId: 'gid-1', calculatedPrice: 100, quantity: 1, taxAmount: 18, shippingPrice: 40 }),
      line({ id: 'l3', quoteGroupId: 'gid-1', calculatedPrice: 100, quantity: 1, taxAmount: 18, shippingPrice: 40 }),
      line({ id: 'l4', quoteGroupId: 'gid-1', calculatedPrice: 100, quantity: 1, taxAmount: 18, shippingPrice: 40 }),
    ];

    const groups = groupCustomerQuotes(lines);
    const activeValue = computeActiveQuoteValue(groups);
    expect(activeValue).toBe(512);
  });

  it('independent quote groups each receive their own shipping once', () => {
    const lines = [
      // Group 1: 2 lines with ₹40 shipping each
      line({ id: 'g1-1', quoteGroupId: 'gid-1', calculatedPrice: 100, quantity: 1, taxAmount: 18, shippingPrice: 40 }),
      line({ id: 'g1-2', quoteGroupId: 'gid-1', calculatedPrice: 100, quantity: 1, taxAmount: 18, shippingPrice: 40 }),
      // Group 2: 2 lines with ₹50 shipping each
      line({ id: 'g2-1', quoteGroupId: 'gid-2', calculatedPrice: 200, quantity: 1, taxAmount: 36, shippingPrice: 50 }),
      line({ id: 'g2-2', quoteGroupId: 'gid-2', calculatedPrice: 200, quantity: 1, taxAmount: 36, shippingPrice: 50 }),
    ];

    const groups = groupCustomerQuotes(lines);
    expect(groups).toHaveLength(2);

    const g1 = groups.find((g) => g.id === 'gid-1')!;
    const g2 = groups.find((g) => g.id === 'gid-2')!;

    expect(g1.shippingPrice).toBe(40);
    expect(g1.total).toBe(200 + 36 + 40); // 276
    expect(g2.shippingPrice).toBe(50);
    expect(g2.total).toBe(400 + 72 + 50); // 522

    const activeValue = computeActiveQuoteValue(groups);
    expect(activeValue).toBe(276 + 522); // 798
  });

  it('a single-line/legacy quote preserves its existing total', () => {
    const legacy = [
      line({ id: 'legacy-1', calculatedPrice: 500, quantity: 2, taxAmount: 180, shippingPrice: 40 }),
    ];

    const groups = groupCustomerQuotes(legacy);
    expect(groups).toHaveLength(1);
    expect(groups[0].subtotal).toBe(1000);
    expect(groups[0].taxAmount).toBe(180);
    expect(groups[0].shippingPrice).toBe(40);
    expect(groups[0].total).toBe(1220);
    expect(computeActiveQuoteValue(groups)).toBe(1220);
  });

  it('rejected and expired quotes remain excluded from active quote value', () => {
    const lines = [
      line({ id: 'active-1', quoteGroupId: 'g-active', calculatedPrice: 100, quantity: 1, taxAmount: 18, shippingPrice: 40, status: 'sent' }),
      line({ id: 'rej-1', quoteGroupId: 'g-rejected', calculatedPrice: 100, quantity: 1, taxAmount: 18, shippingPrice: 40, status: 'rejected' }),
      line({
        id: 'exp-1',
        quoteGroupId: 'g-expired',
        calculatedPrice: 100,
        quantity: 1,
        taxAmount: 18,
        shippingPrice: 40,
        status: 'sent',
        expiresAt: '2020-01-01T00:00:00Z',
      }),
    ];

    const groups = groupCustomerQuotes(lines);
    expect(groups).toHaveLength(3);

    const activeVal = computeActiveQuoteValue(groups);
    // Only active-1 (100 + 18 + 40 = 158) counts
    expect(activeVal).toBe(158);
  });

  it('order-backed quotes use the authoritative order delivery cost when available', () => {
    const lines = [
      line({
        id: 'ord-line-1',
        quoteGroupId: 'gid-ord',
        orderId: 'order-1',
        order: { id: 'order-1', orderNumber: 'FW-100', status: 'placed', deliveryCost: 65 },
        calculatedPrice: 200,
        quantity: 1,
        taxAmount: 36,
        shippingPrice: 40, // line says 40, order deliveryCost says 65
      }),
      line({
        id: 'ord-line-2',
        quoteGroupId: 'gid-ord',
        orderId: 'order-1',
        order: { id: 'order-1', orderNumber: 'FW-100', status: 'placed', deliveryCost: 65 },
        calculatedPrice: 200,
        quantity: 1,
        taxAmount: 36,
        shippingPrice: 40,
      }),
    ];

    const groups = groupCustomerQuotes(lines);
    expect(groups).toHaveLength(1);
    expect(groups[0].shippingPrice).toBe(65);
    expect(groups[0].subtotal).toBe(400);
    expect(groups[0].taxAmount).toBe(72);
    expect(groups[0].total).toBe(400 + 72 + 65); // 537
  });

  it('handles missing or zero shipping values cleanly', () => {
    const lines = [
      line({ id: 'zero-1', quoteGroupId: 'gid-zero', calculatedPrice: 100, quantity: 1, taxAmount: 18, shippingPrice: 0 }),
      line({ id: 'zero-2', quoteGroupId: 'gid-zero', calculatedPrice: 100, quantity: 1, taxAmount: 18, shippingPrice: 0 }),
    ];

    const groups = groupCustomerQuotes(lines);
    expect(groups[0].shippingPrice).toBe(0);
    expect(groups[0].total).toBe(236);
  });

  it('card totals and summary totals agree', () => {
    const lines = [
      line({ id: 'g1-1', quoteGroupId: 'g1', calculatedPrice: 100, quantity: 2, taxAmount: 36, shippingPrice: 40 }),
      line({ id: 'g1-2', quoteGroupId: 'g1', calculatedPrice: 50, quantity: 1, taxAmount: 9, shippingPrice: 40 }),
      line({ id: 'g2-1', quoteGroupId: 'g2', calculatedPrice: 300, quantity: 1, taxAmount: 54, shippingPrice: 60 }),
      line({ id: 'single-1', calculatedPrice: 150, quantity: 1, taxAmount: 27, shippingPrice: 25 }),
    ];

    const groups = groupCustomerQuotes(lines);
    const sumOfCardTotals = groups.reduce((sum, g) => sum + g.total, 0);
    const summaryTotal = computeActiveQuoteValue(groups);

    expect(sumOfCardTotals).toBe(summaryTotal);
    expect(summaryTotal).toBe((250 + 45 + 40) + (300 + 54 + 60) + (150 + 27 + 25));
  });
});
