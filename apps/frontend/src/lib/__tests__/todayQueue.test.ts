import { describe, it, expect } from 'vitest';
import { addBusinessDays, dueDate, floorColumns, isAwaitingRecordedPayment, isLate, isReadyForProduction, partsNeedingPrice, waitedFor, type TodayOrder } from '../todayQueue';

const order = (over: Partial<TodayOrder> = {}): TodayOrder => ({
  id: 'o', orderNumber: 'FW-1', status: 'confirmed', reviewStage: null, productionBlockedReason: null,
  placedAt: '2026-12-10T05:00:00Z', estimatedDays: 7, items: [{ id: 'i' }], ...over,
});

describe('isReadyForProduction: reads the server rule, never guesses', () => {
  it('a paid order the server does not block, not sent yet, is ready', () => {
    expect(isReadyForProduction(order())).toBe(true);
  });
  it('an order with no parts is never offered (the server refuses to send it)', () => {
    expect(isReadyForProduction(order({ items: [] }))).toBe(false);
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
  const now = new Date('2026-12-22T06:00:00Z');
  it('counts business days: Thu 10 Dec + 7 working days = Mon 21 Dec (weekends skipped)', () => {
    expect(addBusinessDays(new Date(2026, 11, 10, 12), 7).getDate()).toBe(21);
    expect(addBusinessDays(new Date(2026, 11, 11, 12), 1).getDay()).toBe(1); // Fri + 1 = Mon
    expect(dueDate(order())!.getDate()).toBe(21);
    expect(dueDate(order({ estimatedDays: null }))).toBeNull();
  });
  it('starts from production, else payment, else placement, not from the Continue click', () => {
    // Draft created 1 Dec, paid 15 Dec, sent 16 Dec: due counts from 16 Dec.
    const o = order({ placedAt: '2026-12-01T05:00:00Z', paidAt: '2026-12-15T05:00:00Z', sentToProductionAt: '2026-12-16T05:00:00Z' });
    expect(dueDate(o)!.getDate()).toBe(25);
    expect(dueDate(order({ placedAt: '2026-12-01T05:00:00Z', paidAt: '2026-12-15T05:00:00Z' }))!.getDate()).toBe(24);
    expect(isLate({ ...o, status: 'in_production' }, now)).toBe(false);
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

describe('isAwaitingRecordedPayment: placed offline orders staff must act on', () => {
  const offline = { status: 'placed', productionBlockedReason: 'paid by bank transfer and no payment is recorded yet' };
  it('a placed or confirmed bank-transfer / Pay Later order with no payment is listed', () => {
    expect(isAwaitingRecordedPayment(order(offline))).toBe(true);
    expect(isAwaitingRecordedPayment(order({ ...offline, status: 'confirmed' }))).toBe(true);
  });
  it('not a review order, not an accepted quote (a follow-up), not once paid or sent', () => {
    expect(isAwaitingRecordedPayment(order({ ...offline, reviewBeforePayment: true }))).toBe(false);
    expect(isAwaitingRecordedPayment(order({ ...offline, status: 'quote_approved' }))).toBe(false);
    expect(isAwaitingRecordedPayment(order({ ...offline, status: 'pending_payment' }))).toBe(false);
    expect(isAwaitingRecordedPayment(order({ ...offline, productionBlockedReason: null }))).toBe(false);
    expect(isAwaitingRecordedPayment(order({ ...offline, sentToProductionAt: '2026-12-16T05:00:00Z' }))).toBe(false);
    expect(isAwaitingRecordedPayment(order({ ...offline, productionBlockedReason: undefined }))).toBe(false);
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
