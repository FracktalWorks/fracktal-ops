import { describe, it, expect } from 'vitest';
import { dueDate, floorColumns, isLate, isReadyForProduction, partsNeedingPrice, waitedFor, type TodayOrder } from '../todayQueue';

const order = (over: Partial<TodayOrder> = {}): TodayOrder => ({
  id: 'o', orderNumber: 'FW-1', status: 'confirmed', reviewStage: null, productionBlockedReason: null,
  placedAt: '2026-12-10T05:00:00Z', estimatedDays: 7, items: [], ...over,
});

describe('isReadyForProduction: reads the server rule, never guesses', () => {
  it('a paid order the server does not block, not sent yet, is ready', () => {
    expect(isReadyForProduction(order())).toBe(true);
  });
  it('a blocked order is not ready (unpaid bank transfer, review order before payment)', () => {
    expect(isReadyForProduction(order({ productionBlockedReason: 'no payment is recorded yet' }))).toBe(false);
  });
  it('an order without the field (older backend) is never offered', () => {
    expect(isReadyForProduction(order({ productionBlockedReason: undefined }))).toBe(false);
  });
  it('already sent, past production, a pre-checkout draft, or still in the quote loop: not ready', () => {
    expect(isReadyForProduction(order({ sentToProductionAt: '2026-12-11T00:00:00Z' }))).toBe(false);
    for (const status of ['in_production', 'quality_check', 'ready', 'shipped', 'delivered', 'cancelled', 'refunded', 'model_confirmed']) {
      expect(isReadyForProduction(order({ status })), status).toBe(false);
    }
    for (const reviewStage of ['needs_quote', 'quote_sent', 'quote_rejected']) {
      expect(isReadyForProduction(order({ reviewStage })), reviewStage).toBe(false);
    }
  });
});

describe('due dates and late orders', () => {
  const now = new Date('2026-12-21T06:00:00Z');
  it('due = placed + estimated days', () => {
    expect(dueDate(order())?.toISOString().slice(0, 10)).toBe('2026-12-17');
    expect(dueDate(order({ estimatedDays: null }))).toBeNull();
  });
  it('past due on the floor is late; shipped is with the courier, not late', () => {
    expect(isLate(order({ status: 'in_production' }), now)).toBe(true);
    expect(isLate(order({ status: 'in_production', placedAt: '2026-12-20T00:00:00Z' }), now)).toBe(false);
    expect(isLate(order({ status: 'shipped' }), now)).toBe(false);
  });
  it('floor columns keep stage order and put the earliest due first', () => {
    const cols = floorColumns([
      order({ id: 'b', status: 'in_production', placedAt: '2026-12-15T00:00:00Z' }),
      order({ id: 'a', status: 'in_production', placedAt: '2026-12-01T00:00:00Z' }),
      order({ id: 's', status: 'shipped' }),
      order({ id: 'x', status: 'delivered' }),
    ]);
    expect(cols.map((c) => c.status)).toEqual(['in_production', 'quality_check', 'ready', 'shipped']);
    expect(cols[0].orders.map((o) => o.id)).toEqual(['a', 'b']);
    expect(cols[3].orders.map((o) => o.id)).toEqual(['s']);
  });
});

describe('small helpers', () => {
  it('parts needing a price: unpriced and printable only (#651)', () => {
    expect(partsNeedingPrice(order({ items: [
      { id: '1', totalPrice: 0 }, { id: '2', totalPrice: 120 }, { id: '3', totalPrice: 0, cannotPrint: true }, { id: '4' },
    ] }))).toBe(2);
  });
  it('waited-for labels', () => {
    const now = new Date('2026-12-21T06:00:00Z');
    expect(waitedFor('2026-12-21T05:30:00Z', now)).toBe('under an hour');
    expect(waitedFor('2026-12-21T01:00:00Z', now)).toBe('5 hours');
    expect(waitedFor('2026-12-20T05:00:00Z', now)).toBe('1 day');
    expect(waitedFor('2026-12-17T06:00:00Z', now)).toBe('4 days');
    expect(waitedFor(null, now)).toBe('');
  });
});
