/**
 * Staff Quotes list: one row per customer request, not one per model.
 *
 * GET /api/quotes/ returns quote LINES (one per part). Lines that belong
 * together already say so in the data: an order (orderId), a customer
 * project (projectId), or one staff quote (quoteGroupId, #298). They're
 * grouped in that order of preference; a line with none of these is its own
 * row.
 *
 * Order first (#433): a submitted order holds the customer's own priced
 * lines (order only) AND the quote staff sent for it (order + project), so
 * grouping by project first split one request into two rows. Once staff have
 * sent a quote, it replaces the customer's own prices: those are counted as
 * superseded, not listed or totalled.
 */

export interface QuoteLine {
  id: string;
  quoteGroupId?: string | null;
  fileName?: string | null;
  customer: { name: string; company?: string | null; email?: string | null } | null;
  order: {
    id: string;
    orderNumber: string;
    status?: string;
    reviewBeforePayment?: boolean;
    /** needs_quote / quote_sent / quote_rejected while a submitted order is in the quote loop */
    reviewStage?: string | null;
  } | null;
  project: { id: string; name: string; displayName?: string; status?: string } | null;
  calculatedPrice: number;
  taxAmount?: number;
  shippingPrice?: number;
  createdAt: string;
  /** Set on lines staff sent; the customer's own priced lines never are */
  sentAt?: string | null;
  material: { name: string } | null;
  quantity: number;
  status: string;
  quoteGroupSnapshot?: {
    totalAmount?: number;
    discountedSubtotal?: number;
  } | null;
}

export type QuoteRowKind = 'project' | 'order' | 'quote' | 'line';

export interface QuoteRow {
  key: string;
  kind: QuoteRowKind;
  title: string;
  /** Where the row's main link goes */
  href: string;
  /** Order rows: the order number (the title may be the project's name) */
  orderNumber?: string;
  customer: QuoteLine['customer'];
  /** The lines of the current quote */
  lines: QuoteLine[];
  /** Earlier lines the current quote replaced (the customer's own prices, older quotes) */
  superseded: number;
  /** Σ unit price × quantity of the current quote, the same total an order charges */
  total: number;
  /** Most recent line */
  updatedAt: string;
  /** A review stage for a submitted order, else one line status if every
   *  line agrees, else counts, e.g. "2 sent · 1 draft" */
  status: string;
  mixedStatus: boolean;
}

/** Review stages (apps/backend/app/services/review_stage.py) */
export const REVIEW_STAGES = ['needs_quote', 'quote_sent', 'quote_rejected'];

export function quoteLineName(line: QuoteLine): string {
  return line.fileName || `Part ${line.id.slice(0, 8).toUpperCase()}`;
}

function rowKey(line: QuoteLine): { key: string; kind: QuoteRowKind } {
  if (line.order?.id) return { key: `order:${line.order.id}`, kind: 'order' };
  if (line.project?.id) return { key: `project:${line.project.id}`, kind: 'project' };
  if (line.quoteGroupId) return { key: `quote:${line.quoteGroupId}`, kind: 'quote' };
  return { key: `line:${line.id}`, kind: 'line' };
}

/** The latest quote staff sent (one send = one quote group); without one, every line. */
function currentQuote(lines: QuoteLine[]): QuoteLine[] {
  const sent = lines.filter((l) => l.sentAt);
  if (sent.length === 0) return lines;
  const latest = sent.reduce((a, b) => (b.sentAt! > a.sentAt! ? b : a));
  return latest.quoteGroupId ? sent.filter((l) => l.quoteGroupId === latest.quoteGroupId) : [latest];
}

function titleAndLink(
  kind: QuoteRowKind,
  ls: QuoteLine[],
  project: QuoteLine['project'] | undefined,
): Pick<QuoteRow, 'title' | 'href' | 'orderNumber'> {
  const first = ls[0];
  if (kind === 'order') {
    const orderNumber = first.order!.orderNumber;
    return {
      orderNumber,
      title: project ? project.displayName || project.name : `Order ${orderNumber}`,
      // Every part, the quote and the next action are on the order page.
      href: `/dashboard/orders/${first.order!.id}`,
    };
  }
  // No staff Projects page (#379): the others open the quote itself.
  const href = `/dashboard/quote/${first.id}`;
  if (kind === 'project') return { title: project!.displayName || project!.name, href };
  if (kind === 'quote' && ls.length > 1) return { title: `${quoteLineName(first)} + ${ls.length - 1} more`, href };
  return { title: quoteLineName(first), href };
}

function summariseStatus(lines: QuoteLine[]): { status: string; mixed: boolean } {
  const counts = new Map<string, number>();
  for (const l of lines) counts.set(l.status, (counts.get(l.status) || 0) + 1);
  if (counts.size <= 1) return { status: lines[0]?.status || '—', mixed: false };
  const parts = [...counts.entries()].sort((a, b) => b[1] - a[1]).map(([s, n]) => `${n} ${s}`);
  return { status: parts.join(' · '), mixed: true };
}

export function groupQuoteLines(lines: QuoteLine[]): QuoteRow[] {
  const groups = new Map<string, { kind: QuoteRowKind; lines: QuoteLine[] }>();
  for (const line of lines) {
    // Pre-checkout draft orders belong in Awaiting checkout, not All Quotes (#646).
    if (line.order?.status === 'model_confirmed') continue;
    const { key, kind } = rowKey(line);
    const g = groups.get(key);
    if (g) g.lines.push(line);
    else groups.set(key, { kind, lines: [line] });
  }

  const rows: QuoteRow[] = [];
  for (const [key, { kind, lines: all }] of groups) {
    const ls = kind === 'order' ? currentQuote(all) : all;
    const first = ls[0];
    const snapshot = ls.find((l) => l.quoteGroupSnapshot)?.quoteGroupSnapshot;
    const total =
      snapshot && typeof snapshot.totalAmount === 'number'
        ? snapshot.totalAmount
        : Math.round(ls.reduce((s, l) => s + (l.calculatedPrice || 0) * (l.quantity || 1), 0) * 100) / 100;
    const updatedAt = all.reduce((m, l) => (l.createdAt > m ? l.createdAt : m), first.createdAt);
    const stage = all.find((l) => l.order?.reviewStage)?.order?.reviewStage;
    const { status, mixed } = stage ? { status: stage, mixed: false } : summariseStatus(ls);
    const project = all.find((l) => l.project)?.project;
    rows.push({
      key, kind, ...titleAndLink(kind, ls, project),
      customer: ls.find((l) => l.customer)?.customer ?? all.find((l) => l.customer)?.customer ?? null,
      lines: ls, superseded: all.length - ls.length, total, updatedAt, status, mixedStatus: mixed,
    });
  }
  return rows.sort((a, b) => (a.updatedAt < b.updatedAt ? 1 : a.updatedAt > b.updatedAt ? -1 : 0));
}

/** Requests whose quote is with the customer: a submitted order's quote,
 *  or a staff quote sent on its own. The dashboard's Pending Quotes. */
export function awaitingCustomer(rows: QuoteRow[]): QuoteRow[] {
  // 'viewed': the customer opened it but hasn't answered (review_stage.py counts it as sent).
  return rows.filter((r) => ['quote_sent', 'sent', 'viewed'].includes(r.status));
}

export interface NeedsQuoteOrderLike {
  id: string;
  orderNumber?: string;
  projectName?: string | null;
  status?: string | null;
  reviewBeforePayment?: boolean | null;
  reviewStage?: string | null;
  subtotal?: number | null;
  totalAmount?: number | null;
  createdAt?: string | null;
  placedAt?: string | null;
  customer?: { name?: string | null; email?: string | null; company?: string | null } | null;
  billingName?: string | null;
  billingCompany?: string | null;
  items?: Array<{ id?: string; fileName?: string; name?: string; quantity?: number; totalPrice?: number }> | null;
}

export const NEEDS_QUOTE_REVIEW_STAGES = new Set(['needs_quote', 'quote_rejected']);

/**
 * Canonical "needs a quote" rule for submitted orders:
 * - reviewBeforePayment === true
 * - status === 'placed'
 * - reviewStage === 'needs_quote' | 'quote_rejected'
 */
export function isSubmittedOrderNeedingQuote(order: NeedsQuoteOrderLike | null | undefined): boolean {
  if (!order) return false;
  return (
    order.reviewBeforePayment === true &&
    order.status === 'placed' &&
    typeof order.reviewStage === 'string' &&
    NEEDS_QUOTE_REVIEW_STAGES.has(order.reviewStage)
  );
}

/** Deduplicated list of submitted orders matching the canonical needs-a-quote rule. */
export function filterNeedsQuoteOrders<T extends NeedsQuoteOrderLike>(orders: readonly T[] | undefined | null): T[] {
  if (!orders || orders.length === 0) return [];
  const seen = new Set<string>();
  const result: T[] = [];
  for (const order of orders) {
    if (!order?.id || seen.has(order.id)) continue;
    if (!isSubmittedOrderNeedingQuote(order)) continue;
    seen.add(order.id);
    result.push(order);
  }
  return result;
}

/**
 * Build exactly one QuoteRow per unique submitted order that needs a staff quote.
 * Preserves grouped quote-line details when present and synthesizes a row when
 * the submitted order has no quote lines (or fell outside paginated quote lines).
 */
export function buildNeedsQuoteRows(
  orders: readonly NeedsQuoteOrderLike[] | undefined | null,
  existingRows: readonly QuoteRow[] = []
): QuoteRow[] {
  const canonicalOrders = filterNeedsQuoteOrders(orders);
  const byOrderId = new Map<string, QuoteRow>();
  for (const row of existingRows) {
    if (row.kind !== 'order') continue;
    const orderId =
      row.lines.find((l) => l.order?.id)?.order?.id ||
      (row.key.startsWith('order:') ? row.key.slice('order:'.length) : undefined);
    if (orderId && !byOrderId.has(orderId)) {
      byOrderId.set(orderId, row);
    }
  }

  return canonicalOrders.map((order) => {
    const existing = byOrderId.get(order.id);
    const canonicalStatus: QuoteRow['status'] =
      order.reviewStage === 'quote_rejected' ? 'quote_rejected' : 'needs_quote';
    if (existing) {
      return {
        ...existing,
        status: canonicalStatus,
        href: `/dashboard/orders/${order.id}`,
      };
    }

    const customerName = order.customer?.name || order.billingName || '';
    const customerCompany = order.customer?.company ?? order.billingCompany ?? null;
    const customerEmail = order.customer?.email ?? null;
    const total = Number(order.totalAmount ?? order.subtotal ?? 0);

    return {
      key: `order:${order.id}`,
      kind: 'order',
      title: order.projectName || (order.orderNumber ? `Order ${order.orderNumber}` : order.id),
      href: `/dashboard/orders/${order.id}`,
      orderNumber: order.orderNumber,
      customer: customerName
        ? { name: customerName, company: customerCompany, email: customerEmail }
        : null,
      lines: [],
      superseded: 0,
      total,
      updatedAt: order.placedAt || order.createdAt || new Date(0).toISOString(),
      status: canonicalStatus,
      mixedStatus: false,
    };
  });
}

/** Submitted orders waiting on staff for a (revised) quote. */
export function needsStaffQuote(rows: QuoteRow[]): QuoteRow[] {
  const seen = new Set<string>();
  return rows.filter((r) => {
    if (r.kind !== 'order') return false;
    if (r.status !== 'needs_quote' && r.status !== 'quote_rejected') return false;
    if (seen.has(r.key)) return false;
    const orderMeta = r.lines.find((l) => l.order)?.order;
    if (orderMeta) {
      if (orderMeta.status && orderMeta.status !== 'placed') return false;
      if (orderMeta.reviewBeforePayment === false) return false;
      if (orderMeta.reviewStage && !NEEDS_QUOTE_REVIEW_STAGES.has(orderMeta.reviewStage)) return false;
    }
    seen.add(r.key);
    return true;
  });
}
