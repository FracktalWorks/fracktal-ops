import { describe, it, expect } from 'vitest';
import {
  STAGE_INFO,
  byWaitingThenAge,
  isAwaitingRecordedPayment,
  isReadyForProduction,
  orderStage,
  orderWaitingOn,
  stageInTab,
  stageSince,
  staffQuoteStage,
  tabForLegacyFilter,
  type RequestStage,
  type TodayOrder,
} from '../todayQueue';

// Orders & quotes (task 1537): every row of the spec's stage table maps to
// its stage, who it waits on, its tab and its next action.

const order = (over: Partial<TodayOrder> = {}): TodayOrder => ({
  id: 'o', orderNumber: 'FW-1', status: 'confirmed', reviewStage: null, productionBlockedReason: null,
  reviewBeforePayment: false, placedAt: '2026-12-10T05:00:00Z', updatedAt: '2026-12-12T05:00:00Z',
  items: [{ id: 'i', totalPrice: 100 }], ...over,
});
const review = (reviewStage: string) =>
  order({ status: 'placed', reviewBeforePayment: true, reviewStage, productionBlockedReason: 'submitted for review' });

const expectRow = (stage: RequestStage, waitingOn: string | null, tab: string | null, action: string | null) => {
  expect(STAGE_INFO[stage]).toMatchObject({ waitingOn, tab, action });
};

describe('the stage table', () => {
  it('Awaiting checkout: model_confirmed, waiting on the customer, hidden unless "Include not submitted"', () => {
    expect(orderStage(order({ status: 'model_confirmed' }))).toBe('awaiting_checkout');
    expectRow('awaiting_checkout', 'customer', null, null);
    expect(stageInTab('awaiting_checkout', 'open')).toBe(false);
    expect(stageInTab('awaiting_checkout', 'open', true)).toBe(true);
    expect(stageInTab('awaiting_checkout', 'needs_quote', true)).toBe(false);
  });

  it('Needs a quote: reviewStage needs_quote, us, Build quote', () => {
    expect(orderStage(review('needs_quote'))).toBe('needs_quote');
    expectRow('needs_quote', 'us', 'needs_quote', 'build_quote');
  });

  it('Quote rejected: reviewStage quote_rejected, us, Create revised quote, under Needs a quote', () => {
    expect(orderStage(review('quote_rejected'))).toBe('quote_rejected');
    expectRow('quote_rejected', 'us', 'needs_quote', 'revise_quote');
  });

  it('Quote not sent: a staff quote with no order, every line draft, us, Send quote', () => {
    expect(staffQuoteStage([{ status: 'draft' }, { status: 'draft' }])).toBe('quote_not_sent');
    expectRow('quote_not_sent', 'us', 'needs_quote', 'send_quote');
  });

  it('Quote sent: reviewStage quote_sent, or a staff quote sent or viewed; the customer; no action', () => {
    expect(orderStage(review('quote_sent'))).toBe('quote_sent');
    expect(staffQuoteStage([{ status: 'sent' }])).toBe('quote_sent');
    expect(staffQuoteStage([{ status: 'viewed' }, { status: 'draft' }])).toBe('quote_sent');
    expectRow('quote_sent', 'customer', 'quote_sent', null);
  });

  it('Awaiting payment: accepted or placed with production blocked, the customer, Record payment', () => {
    for (const status of ['quote_approved', 'pending_payment']) {
      expect(orderStage(order({ status, reviewBeforePayment: true, productionBlockedReason: 'no payment yet' })), status).toBe('awaiting_payment');
    }
    // Today's "Record a payment" orders (bank transfer, Pay Later) are in this tab too.
    const bank = order({ status: 'placed', productionBlockedReason: 'no payment is recorded yet' });
    expect(isAwaitingRecordedPayment(bank)).toBe(true);
    expect(orderStage(bank)).toBe('awaiting_payment');
    expectRow('awaiting_payment', 'customer', 'awaiting_payment', 'record_payment');
    // Recording that payment is our job, so it waits on us; an accepted quote waits on the customer.
    expect(orderWaitingOn(bank)).toBe('us');
    expect(orderWaitingOn(order({ status: 'confirmed', productionBlockedReason: 'no payment is recorded yet' }))).toBe('us');
    expect(orderWaitingOn(order({ status: 'quote_approved', reviewBeforePayment: true, productionBlockedReason: 'no payment yet' }))).toBe('customer');
    expect(orderWaitingOn(order({ status: 'shipped' }))).toBe('courier');
  });

  it('Ready for production: not blocked, not sent, before in_production; us; Send to production', () => {
    const paid = order({ status: 'paid' });
    expect(isReadyForProduction(paid)).toBe(true);
    expect(orderStage(paid)).toBe('ready_for_production');
    expect(orderStage(order({ status: 'confirmed' }))).toBe('ready_for_production');
    expectRow('ready_for_production', 'us', 'ready_for_production', 'send_to_production');
  });

  it('In production / Quality check / Ready: their status, us, all under In production', () => {
    for (const status of ['in_production', 'quality_check', 'ready'] as const) {
      expect(orderStage(order({ status }))).toBe(status);
      expectRow(status, 'us', 'in_production', 'open_order');
    }
    // Sent to production, the status not moved on yet.
    expect(orderStage(order({ status: 'paid', sentToProductionAt: '2026-12-13T00:00:00Z' }))).toBe('in_production');
  });

  it('Shipped: the courier', () => {
    expect(orderStage(order({ status: 'shipped' }))).toBe('shipped');
    expectRow('shipped', 'courier', 'shipped', 'open_order');
  });

  it('Delivered / Cancelled / Refunded: Closed, nobody, no action; not under Open', () => {
    for (const status of ['delivered', 'cancelled', 'refunded'] as const) {
      expect(orderStage(order({ status }))).toBe(status);
      expectRow(status, null, 'closed', null);
      expect(stageInTab(status, 'open')).toBe(false);
      expect(stageInTab(status, 'closed')).toBe(true);
    }
    // A walk-in quote the customer answered, or that lapsed, is closed too.
    expect(staffQuoteStage([{ status: 'accepted' }])).toBe('quote_closed');
    expect(staffQuoteStage([{ status: 'rejected' }, { status: 'expired' }])).toBe('quote_closed');
    expectRow('quote_closed', null, 'closed', null);
  });

  it('Open is every stage that is not closed and not a cart', () => {
    const open = (Object.keys(STAGE_INFO) as RequestStage[]).filter((s) => stageInTab(s, 'open'));
    expect(open.sort()).toEqual(
      ['needs_quote', 'quote_rejected', 'quote_not_sent', 'quote_sent', 'awaiting_payment', 'ready_for_production',
        'in_production', 'quality_check', 'ready', 'shipped', 'other'].sort(),
    );
  });

  it('an open order no rule places (no parts) is still listed, under Open', () => {
    expect(orderStage(order({ status: 'paid', items: [] }))).toBe('other');
    expect(stageInTab('other', 'open')).toBe(true);
  });
});

describe('the Today page predicates are unchanged', () => {
  it('the list puts exactly the orders Today offers for production in Ready for production', () => {
    const orders = [
      order({ id: 'a' }),
      order({ id: 'b', items: [] }),
      order({ id: 'c', productionBlockedReason: 'unpaid' }),
      order({ id: 'd', productionBlockedReason: undefined }),
      order({ id: 'e', sentToProductionAt: '2026-12-11T00:00:00Z' }),
      review('quote_sent'),
    ];
    expect(orders.filter((o) => orderStage(o) === 'ready_for_production').map((o) => o.id))
      .toEqual(orders.filter(isReadyForProduction).map((o) => o.id));
  });
});

describe('sort, age and old links', () => {
  it('waiting on us first, then the longest in stage', () => {
    const rows = [
      { id: 'cust-new', waitingOn: 'customer' as const, since: '2026-12-15T00:00:00Z' },
      { id: 'cust-old', waitingOn: 'customer' as const, since: '2026-12-01T00:00:00Z' },
      { id: 'us-new', waitingOn: 'us' as const, since: '2026-12-20T00:00:00Z' },
      { id: 'closed', waitingOn: null, since: '2026-11-01T00:00:00Z' },
      { id: 'us-old', waitingOn: 'us' as const, since: '2026-12-05T00:00:00Z' },
      { id: 'us-none', waitingOn: 'us' as const, since: null },
      { id: 'courier', waitingOn: 'courier' as const, since: '2026-12-10T00:00:00Z' },
    ];
    expect(byWaitingThenAge(rows).map((r) => r.id)).toEqual(['us-old', 'us-new', 'us-none', 'closed', 'cust-old', 'courier', 'cust-new']);
  });

  it('age reads the nearest timestamp to the stage', () => {
    const o = order({ paidAt: '2026-12-11T00:00:00Z', sentToProductionAt: '2026-12-13T00:00:00Z' });
    expect(stageSince('needs_quote', o)).toBe(o.placedAt);
    expect(stageSince('quote_sent', o, '2026-12-14T00:00:00Z')).toBe('2026-12-14T00:00:00Z');
    expect(stageSince('ready_for_production', o)).toBe(o.paidAt);
    expect(stageSince('in_production', o)).toBe(o.sentToProductionAt);
    expect(stageSince('shipped', o)).toBe(o.updatedAt);
  });

  it('old ?filter= values land on the tab that holds those requests', () => {
    expect(tabForLegacyFilter('needs_quote')).toBe('needs_quote');
    expect(tabForLegacyFilter('pending_payment')).toBe('awaiting_payment');
    expect(tabForLegacyFilter('in_production')).toBe('in_production');
    expect(tabForLegacyFilter('quality_check')).toBe('in_production');
    expect(tabForLegacyFilter('shipped')).toBe('shipped');
    expect(tabForLegacyFilter('cancelled')).toBe('closed');
    expect(tabForLegacyFilter('all')).toBe('open');
    expect(tabForLegacyFilter('awaiting_checkout')).toBe('open');
    expect(tabForLegacyFilter(null)).toBeNull();
  });
});
