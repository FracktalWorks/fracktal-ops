/**
 * The one place an order status gets its human label. StatusBadge's order
 * registry, the staff orders filter and the customer orders list all read
 * these, so a status can't show as "Awaiting payment" in one place and
 * "pending_payment" in another.
 *
 * Kept in a plain .ts file (not StatusBadge.tsx) so the component file only
 * exports components.
 */

/** Staff wording, keyed by the backend OrderStatus enum (schema.prisma). */
export const ORDER_STATUS_LABELS: Record<string, string> = {
  model_confirmed: 'Awaiting checkout',
  pending_payment: 'Awaiting payment',
  paid: 'Paid',
  placed: 'Placed',
  quote_approved: 'Quote accepted',
  confirmed: 'Confirmed',
  in_production: 'In production',
  quality_check: 'Quality check',
  ready: 'Ready',
  shipped: 'Shipped',
  delivered: 'Delivered',
  cancelled: 'Cancelled',
  refunded: 'Refunded',
};

/**
 * Where the customer is told something different from staff. A
 * model_confirmed order is a draft on the customer's side: their parts are
 * confirmed and checkout is theirs to do, so "Awaiting checkout" (a staff
 * view of someone else's order) doesn't fit.
 */
const CUSTOMER_ORDER_STATUS_LABELS: Record<string, string> = {
  model_confirmed: 'Parts confirmed',
};

export type StatusAudience = 'staff' | 'customer';

/**
 * A status the registry doesn't know, in sentence case: every underscore
 * becomes a space and only the first letter is capitalised
 * ("foo_bar_baz" -> "Foo bar baz").
 */
export function humanizeStatus(status: string): string {
  const words = status.replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}

// Own keys only, so a status like "constructor" can't pick up Object.prototype.
function hasOwn(map: Record<string, string>, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(map, key);
}

export function orderStatusLabel(
  status: string,
  { audience = 'staff' }: { audience?: StatusAudience } = {}
): string {
  if (audience === 'customer' && hasOwn(CUSTOMER_ORDER_STATUS_LABELS, status)) {
    return CUSTOMER_ORDER_STATUS_LABELS[status];
  }
  return hasOwn(ORDER_STATUS_LABELS, status) ? ORDER_STATUS_LABELS[status] : humanizeStatus(status);
}
