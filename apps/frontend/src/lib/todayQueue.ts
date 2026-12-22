// The staff Today page's work queue: which orders need us now, in the order
// to work them. Every rule here reads a field the server already decided
// (needs-quote list, follow-ups, productionBlockedReason), so the page never
// keeps a second copy of a business rule.

export interface TodayOrderItem {
  id: string;
  totalPrice?: number | null;
  cannotPrint?: boolean | null;
}

export interface TodayOrder {
  id: string;
  orderNumber: string;
  status: string;
  reviewStage?: string | null;
  totalAmount?: number | null;
  placedAt?: string | null;
  updatedAt?: string | null;
  estimatedDays?: number | null;
  deliveryMethod?: string | null;
  sentToProductionAt?: string | null;
  paidAt?: string | null;
  reviewBeforePayment?: boolean | null;
  /** From the staff orders list: null = may go to production now. */
  productionBlockedReason?: string | null;
  projectName?: string | null;
  billingName?: string | null;
  customer?: { name?: string | null; company?: string | null } | null;
  items?: TodayOrderItem[];
}

/** Statuses on the shop floor, in the order work moves through them. */
export const FLOOR_STAGES = [
  { status: 'in_production', label: 'In production' },
  { status: 'quality_check', label: 'Quality check' },
  { status: 'ready', label: 'Ready' },
  { status: 'shipped', label: 'Shipped' },
] as const;

const PAST_PRODUCTION = new Set(['in_production', 'quality_check', 'ready', 'shipped', 'delivered', 'cancelled', 'refunded']);
const QUOTE_LOOP = new Set(['needs_quote', 'quote_sent', 'quote_rejected']);

export function customerName(o: TodayOrder): string {
  return o.customer?.company || o.billingName || o.customer?.name || 'Unknown customer';
}

/** Parts staff still have to price: no price on the order, and printable (#651). */
export function partsNeedingPrice(o: TodayOrder): number {
  return (o.items ?? []).filter((i) => i.cannotPrint !== true && !((i.totalPrice ?? 0) > 0)).length;
}

/**
 * Paid (or payment recorded), not sent to production yet. Uses the server's
 * productionBlockedReason; an order without the field (older backend) is not
 * counted, so the block can only under-report, never offer a blocked order.
 * An order with no parts can't be sent (the server refuses), so it isn't offered.
 */
export function isReadyForProduction(o: TodayOrder): boolean {
  return (
    !o.sentToProductionAt &&
    o.productionBlockedReason === null &&
    (o.items?.length ?? 0) > 0 &&
    !PAST_PRODUCTION.has(o.status) &&
    o.status !== 'model_confirmed' &&
    !QUOTE_LOOP.has(o.reviewStage ?? '')
  );
}

/**
 * Placed with bank transfer or Pay Later, no payment recorded yet, not sent:
 * staff record the payment (or send it anyway with a reason) on the order
 * page. Accepted quotes waiting for payment (quote_approved, pending_payment)
 * are follow-ups instead, and review orders wait for their quote first.
 */
export function isAwaitingRecordedPayment(o: TodayOrder): boolean {
  return (
    typeof o.productionBlockedReason === 'string' &&
    o.reviewBeforePayment !== true &&
    !o.sentToProductionAt &&
    (o.status === 'placed' || o.status === 'confirmed')
  );
}

/** Adds working days (Monday to Friday) to a date. */
export function addBusinessDays(start: Date, days: number): Date {
  const d = new Date(start);
  let left = days;
  while (left > 0) {
    d.setDate(d.getDate() + 1);
    const day = d.getDay();
    if (day !== 0 && day !== 6) left -= 1;
  }
  return d;
}

/**
 * When the order is expected out: its estimated business days (the order
 * page promises "~N business days"), counted from when production started,
 * else payment, else placement. Not from placedAt alone: that is when the
 * customer first pressed Continue, which can be weeks before they paid.
 */
export function dueDate(o: TodayOrder): Date | null {
  const startIso = o.sentToProductionAt || o.paidAt || o.placedAt;
  if (!startIso || !o.estimatedDays) return null;
  const start = new Date(startIso);
  if (Number.isNaN(start.getTime())) return null;
  return addBusinessDays(start, o.estimatedDays);
}

/** Still on the floor and past its due date. Shipped orders are with the courier. */
export function isLate(o: TodayOrder, now: Date = new Date()): boolean {
  if (o.status === 'shipped') return false;
  const due = dueDate(o);
  return !!due && due.getTime() < now.getTime();
}

export function floorColumns(orders: TodayOrder[]) {
  return FLOOR_STAGES.map((stage) => ({
    ...stage,
    orders: orders
      .filter((o) => o.status === stage.status)
      .sort((a, b) => (dueDate(a)?.getTime() ?? Infinity) - (dueDate(b)?.getTime() ?? Infinity)),
  }));
}

/** Oldest first: the one that has waited longest goes on top. */
export function oldestFirst<T extends { placedAt?: string | null }>(rows: T[]): T[] {
  return [...rows].sort((a, b) => new Date(a.placedAt ?? 0).getTime() - new Date(b.placedAt ?? 0).getTime());
}

/** "5 hours", "1 day", "4 days" since a moment. */
export function waitedFor(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return '';
  const ms = now.getTime() - new Date(iso).getTime();
  if (!(ms >= 0)) return '';
  const hours = Math.floor(ms / 3_600_000);
  if (hours < 1) return 'under an hour';
  if (hours < 24) return `${hours} hour${hours === 1 ? '' : 's'}`;
  const days = Math.floor(hours / 24);
  return `${days} day${days === 1 ? '' : 's'}`;
}
