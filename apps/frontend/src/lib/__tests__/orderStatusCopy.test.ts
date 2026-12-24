import { describe, it, expect } from 'vitest';
import { getOrderStatusCopy, orderStatusKey } from '../orderStatusCopy';

// Every order status the customer page can show (drafts have their own page).
const STATUSES = [
  'placed', 'quote_approved', 'pending_payment', 'paid', 'confirmed',
  'in_production', 'quality_check', 'ready', 'shipped', 'delivered',
  'cancelled', 'refunded',
];

describe('getOrderStatusCopy (#476, #485)', () => {
  it('while online payment is paused, accepted and pending orders say our team will contact them', () => {
    for (const status of ['quote_approved', 'pending_payment']) {
      const copy = getOrderStatusCopy({ status } as any, { onlinePayments: false });
      expect(copy.nextStep).toMatch(/Our team will send you payment details/);
      expect(copy.nextStep).not.toMatch(/Retry Payment|Complete payment/);
    }
    expect(getOrderStatusCopy({ status: 'quote_approved' } as any).nextStep).toMatch(/Complete payment/);
  });

  it.each([
    [{ status: 'cancelled' }, 'cancelled', 'Order cancelled'],
    [{ status: 'refunded' }, 'refunded', 'Order refunded'],
    [{ status: 'placed', reviewStage: 'quote_rejected' }, 'quote_rejected', 'Quote declined'],
    [{ status: 'placed', reviewStage: 'quote_sent' }, 'quote_sent', 'Your quote is ready'],
    [{ status: 'placed', reviewStage: 'needs_quote' }, 'needs_quote', 'Order under review'],
    [{ status: 'placed', reviewBeforePayment: true }, 'needs_quote', 'Order under review'],
    [{ status: 'placed' }, 'placed', 'Order placed'],
    [{ status: 'quote_approved' }, 'quote_approved', 'Quote accepted'],
    [{ status: 'pending_payment' }, 'pending_payment', 'Awaiting payment'],
    [{ status: 'paid' }, 'paid', 'Payment received'],
    [{ status: 'confirmed' }, 'confirmed', 'Order confirmed'],
    [{ status: 'in_production' }, 'in_production', 'In production'],
    [{ status: 'quality_check' }, 'in_production', 'In production'],
    [{ status: 'ready' }, 'ready', 'Order ready'],
    [{ status: 'shipped' }, 'shipped', 'Order shipped'],
    [{ status: 'delivered' }, 'delivered', 'Order delivered'],
    [{ status: 'something_new' }, 'placed', 'Order placed'],
  ])('%o → %s', (order, key, title) => {
    const copy = getOrderStatusCopy(order);
    expect(copy.key).toBe(key);
    expect(copy.title).toBe(title);
    expect(copy.subtitle).not.toBe('');
    expect(copy.nextStep).not.toBe('');
  });

  it('a cancelled or refunded order wins over any quote stage', () => {
    for (const reviewStage of ['quote_sent', 'needs_quote', 'quote_rejected']) {
      expect(orderStatusKey({ status: 'cancelled', reviewStage })).toBe('cancelled');
      expect(orderStatusKey({ status: 'refunded', reviewStage })).toBe('refunded');
    }
  });

  it('only a placed, unreviewed order is called successfully placed', () => {
    for (const status of STATUSES.filter((s) => s !== 'placed')) {
      expect(getOrderStatusCopy({ status }).title).not.toMatch(/placed successfully/i);
    }
  });

  it('never promises production for an order that will not go ahead', () => {
    for (const order of [{ status: 'cancelled' }, { status: 'refunded' }, { status: 'placed', reviewStage: 'quote_rejected' }]) {
      const copy = getOrderStatusCopy(order);
      expect(`${copy.subtitle} ${copy.nextStep}`).not.toMatch(/start production|begin production/i);
    }
  });

  it('never promises email (production email is not set up yet, #395)', () => {
    const orders = [
      ...STATUSES.map((status) => ({ status })),
      ...['quote_sent', 'needs_quote', 'quote_rejected'].map((reviewStage) => ({ status: 'placed', reviewStage })),
    ];
    for (const order of orders) {
      const copy = getOrderStatusCopy(order);
      expect(`${copy.title} ${copy.subtitle} ${copy.nextStep}`).not.toMatch(/e-?mail/i);
    }
  });

  it('a sent quote is accepted on the order page itself, so no link elsewhere', () => {
    const copy = getOrderStatusCopy({ status: 'placed', reviewStage: 'quote_sent' });
    expect(copy.nextStep).toMatch(/Accept quote and pay/);
    expect(copy.action).toBeUndefined();
  });
});
