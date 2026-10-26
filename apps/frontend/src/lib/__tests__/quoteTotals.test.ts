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
