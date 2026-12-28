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

// Golden vectors generated from the server, the source of truth: each row is
// the output of compute_quote_group_snapshot() in
// apps/backend/app/services/quote_totals.py, run on the same parts, custom
// lines and discount (uv run python -c ..., 2026-12-24). The old float
// preview rounded 180.585 down and showed GST ₹180.58 for ₹1,003.25.
describe('computeQuoteTotals matches the server to the paisa', () => {
  const one = (finalPrice: number) => ({ quantity: 1, finalPrice, marginPerUnit: 0 });
  const cases: Array<{
    name: string;
    items: Array<{ quantity: number; finalPrice: number; marginPerUnit: number }>;
    custom: number;
    discountPercent: number;
    server: { subtotal: number; discount: number; tax: number; total: number };
  }> = [
    { name: '₹1,003.25, no discount', items: [one(1003.25)], custom: 0, discountPercent: 0,
      server: { subtotal: 1003.25, discount: 0, tax: 180.59, total: 1183.84 } },
    { name: '₹1,000.25', items: [one(1000.25)], custom: 0, discountPercent: 0,
      server: { subtotal: 1000.25, discount: 0, tax: 180.05, total: 1180.3 } },
    { name: '₹0.25 (4.5 paise of GST rounds up to 5)', items: [one(0.25)], custom: 0, discountPercent: 0,
      server: { subtotal: 0.25, discount: 0, tax: 0.05, total: 0.3 } },
    { name: '10% off ₹1,003.25 (100.325 rounds up)', items: [one(1003.25)], custom: 0, discountPercent: 10,
      server: { subtotal: 1003.25, discount: 100.33, tax: 162.53, total: 1065.45 } },
    // Server input: one part at 899.50 plus a custom line of 3 x 34.75.
    { name: 'a part plus a custom line', items: [one(899.5)], custom: 104.25, discountPercent: 0,
      server: { subtotal: 1003.75, discount: 0, tax: 180.68, total: 1184.43 } },
    // Server input: 1250.15 x 1 and 125.05 x 2.
    { name: 'two parts', items: [one(1250.15), { quantity: 2, finalPrice: 250.1, marginPerUnit: 0 }],
      custom: 0, discountPercent: 0,
      server: { subtotal: 1500.25, discount: 0, tax: 270.05, total: 1770.3 } },
  ];

  it.each(cases)('$name', ({ items, custom, discountPercent, server }) => {
    const t = computeQuoteTotals(items, custom, discountPercent);
    expect({ subtotal: t.subtotal, discount: t.discount, tax: t.tax, total: t.total }).toEqual(server);
  });
});

// Generated from the server (compute_quote_group_snapshot in
// apps/backend/app/services/quote_totals.py), which builds each part line
// as round(calculatedPrice x quantity, 2) from the saved UNIT price.
describe('computeQuoteTotals builds multi-quantity lines from the unit price, as the server does', () => {
  it('an engine-priced part at qty 5 is the rounded unit x 5, not the engine line total', () => {
    // Engine: unit 2402.004 -> calculatedPrice 2402.00, total_price round(2402.004 x 5) = 12010.02.
    const t = computeQuoteTotals(
      [{ quantity: 5, finalPrice: 12010.02, unitPrice: 2402, marginPerUnit: 0 }], 0, 0,
    );
    expect({ subtotal: t.subtotal, tax: t.tax, total: t.total })
      .toEqual({ subtotal: 12010, tax: 2161.8, total: 14171.8 });
  });

  it('qty 6 at ₹3,952.06 gives the server GST', () => {
    const t = computeQuoteTotals(
      [{ quantity: 6, finalPrice: 23712.38, unitPrice: 3952.06, marginPerUnit: 0 }], 0, 0,
    );
    expect({ subtotal: t.subtotal, tax: t.tax, total: t.total })
      .toEqual({ subtotal: 23712.36, tax: 4268.22, total: 27980.58 });
  });

  it('a reopened quote line (finalPrice set to the unit price) counts every unit', () => {
    const t = computeQuoteTotals(
      [{ quantity: 3, finalPrice: 500, unitPrice: 500, marginPerUnit: 0 }], 0, 0,
    );
    expect({ subtotal: t.subtotal, tax: t.tax, total: t.total })
      .toEqual({ subtotal: 1500, tax: 270, total: 1770 });
  });

  it('two such lines together', () => {
    const t = computeQuoteTotals(
      [
        { quantity: 5, finalPrice: 12010.02, unitPrice: 2402, marginPerUnit: 0 },
        { quantity: 3, finalPrice: 500, unitPrice: 500, marginPerUnit: 0 },
      ], 0, 0,
    );
    expect({ subtotal: t.subtotal, tax: t.tax, total: t.total })
      .toEqual({ subtotal: 13510, tax: 2431.8, total: 15941.8 });
  });
});
