import { isSubmittedOrderNeedingQuote } from './quoteRows';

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

// ── Request stages: one row per request on Orders & quotes (task 1537) ──────
// The list and Today read the same predicates above (isReadyForProduction,
// isSubmittedOrderNeedingQuote, the floor statuses), so a tab count and the
// matching Today block can't disagree. A request is a customer order, or a
// staff quote with no order (a walk-in). Worked out in the browser from the
// existing queries for now; moving it to the server is a follow-up.

export type RequestStage =
  | 'awaiting_checkout'
  | 'needs_quote'
  | 'quote_rejected'
  | 'quote_not_sent'
  | 'quote_sent'
  | 'awaiting_payment'
  | 'ready_for_production'
  | 'in_production'
  | 'quality_check'
  | 'ready'
  | 'shipped'
  | 'delivered'
  | 'cancelled'
  | 'refunded'
  /** A walk-in quote the customer accepted, declined, or that expired or was withdrawn */
  | 'quote_closed'
  /** An open order no rule above places (e.g. no parts): listed under Open only */
  | 'other';

export type WaitingOn = 'us' | 'customer' | 'courier';

/** The list's tabs, in order. Open is every stage that isn't closed. */
export const STAGE_TABS = [
  'open',
  'needs_quote',
  'quote_sent',
  'awaiting_payment',
  'ready_for_production',
  'in_production',
  'shipped',
  'closed',
] as const;
export type StageTab = (typeof STAGE_TABS)[number];

export type StageAction =
  | 'build_quote'
  | 'revise_quote'
  | 'send_quote'
  | 'record_payment'
  | 'send_to_production'
  | 'open_order';

export interface StageInfo {
  /** Who has to act next; null once the request is closed */
  waitingOn: WaitingOn | null;
  /** The tab besides Open; null = Open only (or, for carts, hidden) */
  tab: Exclude<StageTab, 'open'> | null;
  /** The row's next-action button (navigation only); null = none */
  action: StageAction | null;
  /** Not counted under Open */
  closed: boolean;
}

export const STAGE_INFO: Record<RequestStage, StageInfo> = {
  awaiting_checkout: { waitingOn: 'customer', tab: null, action: null, closed: false },
  needs_quote: { waitingOn: 'us', tab: 'needs_quote', action: 'build_quote', closed: false },
  quote_rejected: { waitingOn: 'us', tab: 'needs_quote', action: 'revise_quote', closed: false },
  quote_not_sent: { waitingOn: 'us', tab: 'needs_quote', action: 'send_quote', closed: false },
  quote_sent: { waitingOn: 'customer', tab: 'quote_sent', action: null, closed: false },
  awaiting_payment: { waitingOn: 'customer', tab: 'awaiting_payment', action: 'record_payment', closed: false },
  ready_for_production: { waitingOn: 'us', tab: 'ready_for_production', action: 'send_to_production', closed: false },
  in_production: { waitingOn: 'us', tab: 'in_production', action: 'open_order', closed: false },
  quality_check: { waitingOn: 'us', tab: 'in_production', action: 'open_order', closed: false },
  ready: { waitingOn: 'us', tab: 'in_production', action: 'open_order', closed: false },
  shipped: { waitingOn: 'courier', tab: 'shipped', action: 'open_order', closed: false },
  delivered: { waitingOn: null, tab: 'closed', action: null, closed: true },
  cancelled: { waitingOn: null, tab: 'closed', action: null, closed: true },
  refunded: { waitingOn: null, tab: 'closed', action: null, closed: true },
  quote_closed: { waitingOn: null, tab: 'closed', action: null, closed: true },
  other: { waitingOn: 'us', tab: null, action: 'open_order', closed: false },
};

const STATUS_STAGES = new Set<RequestStage>([
  'in_production', 'quality_check', 'ready', 'shipped', 'delivered', 'cancelled', 'refunded',
]);
// Accepted or placed, the server still blocks production on payment.
const AWAITING_PAYMENT_STATUSES = new Set(['placed', 'confirmed', 'quote_approved', 'pending_payment']);

/** Where a customer order is. */
export function orderStage(o: TodayOrder): RequestStage {
  if (o.status === 'model_confirmed') return 'awaiting_checkout';
  if (STATUS_STAGES.has(o.status as RequestStage)) return o.status as RequestStage;
  const submitted = { id: o.id, status: o.status, reviewBeforePayment: o.reviewBeforePayment, reviewStage: o.reviewStage };
  if (isSubmittedOrderNeedingQuote(submitted)) return o.reviewStage === 'quote_rejected' ? 'quote_rejected' : 'needs_quote';
  if (o.reviewStage === 'quote_sent') return 'quote_sent';
  // Sent, the status not moved on yet: it's with the floor.
  if (o.sentToProductionAt) return 'in_production';
  if (isReadyForProduction(o)) return 'ready_for_production';
  if (typeof o.productionBlockedReason === 'string' && AWAITING_PAYMENT_STATUSES.has(o.status)) return 'awaiting_payment';
  return 'other';
}

/**
 * Who has to act next on an order. A bank-transfer or Pay Later order
 * waiting for its payment is ours: staff record the payment, or send it to
 * production with a reason (Today lists it under "Record a payment").
 */
export function orderWaitingOn(o: TodayOrder, stage: RequestStage = orderStage(o)): WaitingOn | null {
  if (stage === 'awaiting_payment' && isAwaitingRecordedPayment(o)) return 'us';
  return STAGE_INFO[stage].waitingOn;
}

/** Where a staff quote with no order (a walk-in) is, from its line statuses. */
export function staffQuoteStage(lines: ReadonlyArray<{ status: string }>): RequestStage {
  const statuses = new Set(lines.map((l) => l.status));
  // 'viewed': the customer opened it but hasn't answered (review_stage.py counts it as sent).
  if (statuses.has('sent') || statuses.has('viewed')) return 'quote_sent';
  if (statuses.has('draft')) return 'quote_not_sent';
  return 'quote_closed';
}

/** Is this stage listed under that tab? Carts only with "Include not submitted". */
export function stageInTab(stage: RequestStage, tab: StageTab, includeNotSubmitted = false): boolean {
  if (stage === 'awaiting_checkout') return includeNotSubmitted && tab === 'open';
  const info = STAGE_INFO[stage];
  return tab === 'open' ? !info.closed : info.tab === tab;
}

/**
 * Roughly when the request entered its stage. There is no stage-entered
 * timestamp yet, so this reads the nearest field: placement for a new
 * request, the send time for a quote with the customer, payment for one
 * ready to send, else the order's last update. A follow-up adds the real one.
 */
export function stageSince(stage: RequestStage, o: TodayOrder, quoteSentAt?: string | null): string | null {
  switch (stage) {
    case 'needs_quote':
      return o.placedAt ?? null;
    case 'quote_sent':
      return quoteSentAt ?? o.updatedAt ?? o.placedAt ?? null;
    case 'awaiting_payment':
      return o.status === 'placed' ? o.placedAt ?? null : o.updatedAt ?? o.placedAt ?? null;
    case 'ready_for_production':
      return o.paidAt ?? o.updatedAt ?? o.placedAt ?? null;
    case 'in_production':
      return o.sentToProductionAt ?? o.updatedAt ?? o.placedAt ?? null;
    default:
      return o.updatedAt ?? o.placedAt ?? null;
  }
}

/** The list's order: waiting on us first, then whoever has waited longest. */
export function byWaitingThenAge<T extends { waitingOn: WaitingOn | null; since: string | null }>(rows: readonly T[]): T[] {
  const rank = (r: T) => (r.waitingOn === 'us' ? 0 : 1);
  const time = (r: T) => {
    const t = r.since ? new Date(r.since).getTime() : NaN;
    return Number.isNaN(t) ? Infinity : t;
  };
  return [...rows].sort((a, b) => rank(a) - rank(b) || time(a) - time(b));
}

/**
 * Old list URLs: Orders took ?filter=<order status> (or needs_quote /
 * awaiting_checkout), All Quotes took ?filter=needs_quote. Each lands on the
 * tab that now holds those requests.
 */
export function tabForLegacyFilter(filter: string | null | undefined): StageTab | null {
  if (!filter) return null;
  if ((STAGE_TABS as readonly string[]).includes(filter)) return filter as StageTab;
  switch (filter) {
    case 'quote_rejected':
      return 'needs_quote';
    case 'quote_approved':
    case 'pending_payment':
      return 'awaiting_payment';
    case 'paid':
      return 'ready_for_production';
    case 'quality_check':
    case 'ready':
      return 'in_production';
    case 'delivered':
    case 'cancelled':
    case 'refunded':
      return 'closed';
    default:
      // all, placed, confirmed, awaiting_checkout, model_confirmed: several stages.
      return 'open';
  }
}
