import { describe, it, expect } from 'vitest';
import { orderStatusLabel } from '../statusLabels';

// Every value of `enum OrderStatus` in apps/backend/prisma/schema.prisma,
// copied by hand (2026-12-24). Add a value here when the enum grows.
const ORDER_STATUSES = [
  'placed',
  'confirmed',
  'model_confirmed',
  'quote_approved',
  'in_production',
  'quality_check',
  'ready',
  'shipped',
  'delivered',
  'pending_payment',
  'paid',
  'cancelled',
  'refunded',
] as const;

describe('orderStatusLabel', () => {
  it.each(ORDER_STATUSES)('gives %s a human label, for staff and customers', (status) => {
    for (const audience of ['staff', 'customer'] as const) {
      const label = orderStatusLabel(status, { audience });
      expect(label).not.toBe(status);
      expect(label).not.toContain('_');
      // Sentence case: capital first letter, the rest lower case (no Title
      // Case). None of the labels has a proper noun or an acronym; if one
      // ever does, list it as an explicit exception here.
      expect(label.charAt(0)).toBe(label.charAt(0).toUpperCase());
      expect(label.slice(1)).toBe(label.slice(1).toLowerCase());
    }
  });

  it('pins every staff and customer label exactly', () => {
    const staff = Object.fromEntries(ORDER_STATUSES.map((s) => [s, orderStatusLabel(s)]));
    const customer = Object.fromEntries(
      ORDER_STATUSES.map((s) => [s, orderStatusLabel(s, { audience: 'customer' })]),
    );
    expect({ staff, customer }).toMatchInlineSnapshot(`
      {
        "customer": {
          "cancelled": "Cancelled",
          "confirmed": "Confirmed",
          "delivered": "Delivered",
          "in_production": "In production",
          "model_confirmed": "Parts confirmed",
          "paid": "Paid",
          "pending_payment": "Awaiting payment",
          "placed": "Placed",
          "quality_check": "Quality check",
          "quote_approved": "Quote accepted",
          "ready": "Ready",
          "refunded": "Refunded",
          "shipped": "Shipped",
        },
        "staff": {
          "cancelled": "Cancelled",
          "confirmed": "Confirmed",
          "delivered": "Delivered",
          "in_production": "In production",
          "model_confirmed": "Awaiting checkout",
          "paid": "Paid",
          "pending_payment": "Awaiting payment",
          "placed": "Placed",
          "quality_check": "Quality check",
          "quote_approved": "Quote accepted",
          "ready": "Ready",
          "refunded": "Refunded",
          "shipped": "Shipped",
        },
      }
    `);
  });

  it('keeps the approved staff wording', () => {
    expect(orderStatusLabel('pending_payment')).toBe('Awaiting payment');
    expect(orderStatusLabel('model_confirmed')).toBe('Awaiting checkout');
    expect(orderStatusLabel('in_production')).toBe('In production');
  });

  it('tells the customer their draft has its parts confirmed', () => {
    expect(orderStatusLabel('model_confirmed', { audience: 'customer' })).toBe('Parts confirmed');
    expect(orderStatusLabel('pending_payment', { audience: 'customer' })).toBe('Awaiting payment');
  });

  it('shows an unknown status in sentence case, every underscore replaced', () => {
    expect(orderStatusLabel('foo_bar_baz')).toBe('Foo bar baz');
    expect(orderStatusLabel('foo_bar_baz', { audience: 'customer' })).toBe('Foo bar baz');
  });

  it('does not read inherited object keys as labels', () => {
    expect(orderStatusLabel('constructor')).toBe('Constructor');
  });
});
