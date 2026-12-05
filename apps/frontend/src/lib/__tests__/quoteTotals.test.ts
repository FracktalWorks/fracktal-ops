import { describe, it, expect } from 'vitest';
import { computeQuoteLineSubtotal, computeQuoteLineTotal, computeQuoteTotals } from '../quoteTotals';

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

describe('computeQuoteLineSubtotal & computeQuoteLineTotal (#555)', () => {
  it('multiplies per-unit calculatedPrice by quantity > 1 and adds tax + shipping', () => {
    expect(computeQuoteLineSubtotal(200, 10)).toBe(2000);
    expect(
      computeQuoteLineTotal({ calculatedPrice: 200, quantity: 10, taxAmount: 25, shippingPrice: 50 }),
    ).toBe(2075);
  });

  it('preserves quantity 1 behavior', () => {
    expect(computeQuoteLineSubtotal(200, 1)).toBe(200);
    expect(
      computeQuoteLineTotal({ calculatedPrice: 200, quantity: 1, taxAmount: 25, shippingPrice: 50 }),
    ).toBe(275);
  });

  it('falls back to 1 unit when quantity is null, undefined, NaN, or 0', () => {
    for (const badQty of [null, undefined, Number.NaN, 0, -2]) {
      expect(computeQuoteLineSubtotal(200, badQty)).toBe(200);
      expect(
        computeQuoteLineTotal({ calculatedPrice: 200, quantity: badQty, taxAmount: 25, shippingPrice: 50 }),
      ).toBe(275);
    }
  });

  it('handles null, undefined, and NaN money fields safely', () => {
    expect(computeQuoteLineSubtotal(null, 5)).toBe(0);
    expect(computeQuoteLineSubtotal(undefined, 5)).toBe(0);
    expect(computeQuoteLineSubtotal(Number.NaN, 5)).toBe(0);
    expect(
      computeQuoteLineTotal({
        calculatedPrice: 100,
        quantity: 2,
        taxAmount: null,
        shippingPrice: Number.NaN,
      }),
    ).toBe(200);
  });

  it('supports decimal quantities and decimal unit prices with 2-decimal rounding', () => {
    expect(computeQuoteLineSubtotal(19.99, 3)).toBe(59.97);
    expect(computeQuoteLineSubtotal(123.45, 2.5)).toBe(308.63);
    expect(
      computeQuoteLineTotal({
        calculatedPrice: 19.99,
        quantity: 3,
        taxAmount: 10.79,
        shippingPrice: 40,
      }),
    ).toBe(110.76);
  });
});
