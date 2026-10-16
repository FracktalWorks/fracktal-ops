/**
 * Staff Quotes list: one row per customer request, not one per model.
 *
 * GET /api/quotes/ returns quote LINES (one per part). Lines that belong
 * together already say so in the data: a customer project (projectId), an
 * order (orderId), or one staff quote (quoteGroupId, #298). They're grouped
 * in that order of preference; a line with none of these is its own row.
 */

export interface QuoteLine {
  id: string;
  quoteGroupId?: string | null;
  fileName?: string | null;
  customer: { name: string; company?: string | null; email?: string | null } | null;
  order: { id: string; orderNumber: string } | null;
  project: { id: string; name: string; displayName?: string; status?: string } | null;
  calculatedPrice: number;
  taxAmount?: number;
  shippingPrice?: number;
  createdAt: string;
  material: { name: string } | null;
  quantity: number;
  status: string;
}

export type QuoteRowKind = 'project' | 'order' | 'quote' | 'line';

export interface QuoteRow {
  key: string;
  kind: QuoteRowKind;
  title: string;
  /** Where the row's main link goes */
  href: string;
  customer: QuoteLine['customer'];
  lines: QuoteLine[];
  /** Σ unit price × quantity, the same total an order charges */
  total: number;
  /** Most recent line */
  updatedAt: string;
  /** One status if every line agrees, else counts, e.g. "2 sent · 1 draft" */
  status: string;
  mixedStatus: boolean;
}

export function quoteLineName(line: QuoteLine): string {
  return line.fileName || `Part ${line.id.slice(0, 8).toUpperCase()}`;
}

function rowKey(line: QuoteLine): { key: string; kind: QuoteRowKind } {
  if (line.project?.id) return { key: `project:${line.project.id}`, kind: 'project' };
  if (line.order?.id) return { key: `order:${line.order.id}`, kind: 'order' };
  if (line.quoteGroupId) return { key: `quote:${line.quoteGroupId}`, kind: 'quote' };
  return { key: `line:${line.id}`, kind: 'line' };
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
    const { key, kind } = rowKey(line);
    const g = groups.get(key);
    if (g) g.lines.push(line);
    else groups.set(key, { kind, lines: [line] });
  }

  const rows: QuoteRow[] = [];
  for (const [key, { kind, lines: ls }] of groups) {
    const first = ls[0];
    const total = Math.round(ls.reduce((s, l) => s + (l.calculatedPrice || 0) * (l.quantity || 1), 0) * 100) / 100;
    const updatedAt = ls.reduce((m, l) => (l.createdAt > m ? l.createdAt : m), first.createdAt);
    const { status, mixed } = summariseStatus(ls);
    let title: string;
    let href: string;
    if (kind === 'project') {
      title = first.project!.displayName || first.project!.name;
      // No staff Projects page (#379): open the quote itself.
      href = `/dashboard/quote/${first.id}`;
    } else if (kind === 'order') {
      title = `Order ${first.order!.orderNumber}`;
      href = `/dashboard/orders/${first.order!.id}`;
    } else if (kind === 'quote') {
      title = ls.length === 1 ? quoteLineName(first) : `${quoteLineName(first)} + ${ls.length - 1} more`;
      href = `/dashboard/quote/${first.id}`;
    } else {
      title = quoteLineName(first);
      href = `/dashboard/quote/${first.id}`;
    }
    rows.push({
      key, kind, title, href,
      customer: ls.find((l) => l.customer)?.customer ?? null,
      lines: ls, total, updatedAt, status, mixedStatus: mixed,
    });
  }
  return rows.sort((a, b) => (a.updatedAt < b.updatedAt ? 1 : a.updatedAt > b.updatedAt ? -1 : 0));
}
