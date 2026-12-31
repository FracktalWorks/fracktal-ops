import { describe, it, expect } from 'vitest';
import { projectDisplayName, isAutoProjectName } from '../projectName';
import { awaitingCustomer, groupQuoteLines, needsStaffQuote, type QuoteLine } from '../quoteRows';

// Mirrors apps/backend/test_project_names.py -- same rule on both sides.
const CREATED = '2026-10-13T06:00:00Z'; // 13 Oct in India

describe('projectDisplayName', () => {
  it('builds auto names from the parts and the day', () => {
    expect(projectDisplayName('Project 7', ['gear.stl', 'Bracket.STL', 'clip.stl', 'arm.3mf'], CREATED)).toBe('arm + 3 parts · 13 Oct');
    expect(projectDisplayName('Project 1', ['Bracket.stl', 'clip.stl'], CREATED)).toBe('Bracket + 1 part · 13 Oct');
    expect(projectDisplayName('', ['Bracket.stl'], CREATED)).toBe('Bracket · 13 Oct');
    expect(projectDisplayName('Project', [], CREATED)).toBe('Untitled project · 13 Oct');
  });

  it('keeps a name the customer typed', () => {
    expect(projectDisplayName('  Drone frame v2 ', ['a.stl'], CREATED)).toBe('Drone frame v2');
    expect(isAutoProjectName('Project Alpha')).toBe(false);
    expect(isAutoProjectName('project 12')).toBe(true);
  });

  it('never renumbers: the name depends only on the project itself', () => {
    expect(projectDisplayName('Project 2', ['clip.stl'], CREATED)).toBe(projectDisplayName('Project 1', ['clip.stl'], CREATED));
  });

  it('reads old hash file names as "Part" and uses the India day', () => {
    expect(projectDisplayName('Project 1', [`06c56dc2${'0'.repeat(56)}.stl`], CREATED)).toBe('Part · 13 Oct');
    expect(projectDisplayName('Project 1', ['a.stl'], '2026-10-12T20:00:00Z')).toBe('a · 13 Oct');
  });
});

function line(over: Partial<QuoteLine> & { id: string }): QuoteLine {
  return {
    customer: { name: 'Asha' }, order: null, project: null, calculatedPrice: 100, quantity: 1,
    createdAt: '2026-10-13T06:00:00Z', material: { name: 'PLA' }, status: 'draft', ...over,
  };
}

describe('groupQuoteLines (staff Quotes list)', () => {
  it('shows one row per project, with its parts, total and status', () => {
    const project = { id: 'p1', name: 'Project 1', displayName: 'Bracket + 1 part · 13 Oct' };
    const rows = groupQuoteLines([
      line({ id: 'a', project, fileName: 'Bracket.stl', calculatedPrice: 100, quantity: 2 }),
      line({ id: 'b', project, fileName: 'clip.stl', calculatedPrice: 50, createdAt: '2026-10-13T07:00:00Z' }),
      line({ id: 'c', fileName: 'solo.stl' }),
    ]);
    expect(rows).toHaveLength(2);
    const p = rows.find((r) => r.kind === 'project')!;
    expect(p.title).toBe('Bracket + 1 part · 13 Oct');
    expect(p.lines.map((l) => l.id)).toEqual(['a', 'b']);
    expect(p.total).toBe(250);
    expect(p.status).toBe('draft');
    expect(p.href).toBe('/dashboard/quote/a'); // no staff Projects page (#379)
    expect(rows[0]).toBe(p); // most recent activity first
  });

  it('groups by order, then staff quote group; summarises mixed statuses', () => {
    const order = { id: 'o1', orderNumber: 'FW-1' };
    const rows = groupQuoteLines([
      line({ id: 'a', order, status: 'sent' }),
      line({ id: 'b', order, status: 'sent' }),
      line({ id: 'c', order, status: 'draft' }),
      line({ id: 'd', quoteGroupId: 'g1', fileName: 'x.stl' }),
      line({ id: 'e', quoteGroupId: 'g1', fileName: 'y.stl' }),
    ]);
    const o = rows.find((r) => r.kind === 'order')!;
    expect(o.title).toBe('Order FW-1');
    expect(o.mixedStatus).toBe(true);
    expect(o.status).toBe('2 sent · 1 draft');
    const q = rows.find((r) => r.kind === 'quote')!;
    expect(q.title).toBe('x.stl + 1 more');
  });

  // #433, found live on FW-1A16767E387: the customer's own prices (order
  // only, "accepted") and staff's quote (order + project, "sent") showed as
  // two rows with different totals.
  it('shows a submitted order once, priced at the quote staff sent', () => {
    const order = { id: 'o1', orderNumber: 'FW-1A16767E387', reviewStage: 'quote_sent' };
    const project = { id: 'p1', name: 'Project 1', displayName: 'Untitled project · 23 Oct' };
    const rows = groupQuoteLines([
      line({ id: 'own1', order, customer: null, status: 'accepted', calculatedPrice: 180 }),
      line({ id: 'own2', order, customer: null, status: 'accepted', calculatedPrice: 249.92 }),
      line({ id: 's1', order, project, quoteGroupId: 'g1', status: 'sent', sentAt: '2026-10-23T06:00:00Z', calculatedPrice: 184.46 }),
      line({ id: 's2', order, project, quoteGroupId: 'g1', status: 'sent', sentAt: '2026-10-23T06:00:00Z', calculatedPrice: 306.17 }),
    ]);
    expect(rows).toHaveLength(1);
    const [r] = rows;
    expect(r.kind).toBe('order');
    expect(r.title).toBe('Untitled project · 23 Oct');
    expect(r.orderNumber).toBe('FW-1A16767E387');
    expect(r.lines.map((l) => l.id)).toEqual(['s1', 's2']);
    expect(r.superseded).toBe(2);
    expect(r.total).toBe(490.63);
    expect(r.status).toBe('quote_sent');
    expect(r.customer?.name).toBe('Asha');
    expect(r.href).toBe('/dashboard/orders/o1'); // every part, not the first line's page
    expect(awaitingCustomer(rows)).toHaveLength(1);
  });

  it('a revised quote replaces the earlier one', () => {
    const order = { id: 'o1', orderNumber: 'FW-2', reviewStage: 'quote_sent' };
    const rows = groupQuoteLines([
      line({ id: 'old', order, quoteGroupId: 'g1', status: 'rejected', sentAt: '2026-10-20T06:00:00Z', calculatedPrice: 900 }),
      line({ id: 'new', order, quoteGroupId: 'g2', status: 'sent', sentAt: '2026-10-22T06:00:00Z', calculatedPrice: 700 }),
    ]);
    expect(rows[0].lines.map((l) => l.id)).toEqual(['new']);
    expect(rows[0].total).toBe(700);
  });

  it('a staff quote the customer has opened is still waiting on them', () => {
    const rows = groupQuoteLines([line({ id: 'v', quoteGroupId: 'g9', status: 'viewed' })]);
    expect(awaitingCustomer(rows)).toHaveLength(1);
  });

  it('uses incl-GST order.totalAmount or line tax+shipping so dashboard pipeline matches customer quotes', () => {
    // Mirrors FW-1A297D32F88 (₹4,687.62 subtotal, ₹843.77 GST, ₹40.00 delivery = ₹5,571.39)
    // and FW-1A29855CF33 (₹1,008.19 subtotal, ₹181.47 GST, ₹200.52 delivery = ₹1,390.18).
    const rows = groupQuoteLines([
      line({
        id: 'o1-l1',
        order: { id: 'o1', orderNumber: 'FW-1A297D32F88', reviewStage: 'quote_sent', totalAmount: 5571.39 },
        quoteGroupId: 'g1',
        status: 'sent',
        sentAt: '2026-12-20T06:00:00Z',
        calculatedPrice: 4687.62,
        taxAmount: 843.77,
        shippingPrice: 0,
      }),
      line({
        id: 'o2-l1',
        order: { id: 'o2', orderNumber: 'FW-1A29855CF33', reviewStage: 'quote_sent', totalAmount: 1390.18 },
        quoteGroupId: 'g2',
        status: 'sent',
        sentAt: '2026-12-21T06:00:00Z',
        calculatedPrice: 1008.19,
        taxAmount: 181.47,
        shippingPrice: 0,
      }),
      line({
        id: 'solo',
        quoteGroupId: 'g3',
        status: 'sent',
        sentAt: '2026-12-22T06:00:00Z',
        calculatedPrice: 500,
        taxAmount: 90,
        shippingPrice: 40,
      }),
    ]);

    const byKey = new Map(rows.map((r) => [r.key, r]));
    expect(byKey.get('order:o1')?.total).toBe(5571.39);
    expect(byKey.get('order:o2')?.total).toBe(1390.18);
    expect(byKey.get('quote:g3')?.total).toBe(630);
    // Pipeline of the two order-backed quotes matches Customer /quotes exactly
    expect(byKey.get('order:o1')!.total + byKey.get('order:o2')!.total).toBeCloseTo(6961.57, 2);
  });

  it('prefers quoteGroupSnapshot.totalAmount over order.totalAmount and line sums when present', () => {
    const rows = groupQuoteLines([
      line({
        id: 'snap-1',
        order: { id: 'o-snap', orderNumber: 'FW-SNAP', reviewStage: 'quote_sent', totalAmount: 9999 },
        quoteGroupId: 'g-snap',
        status: 'sent',
        sentAt: '2026-12-22T06:00:00Z',
        calculatedPrice: 1000,
        taxAmount: 180,
        shippingPrice: 40,
        quoteGroupSnapshot: { totalAmount: 1120 },
      }),
    ]);
    expect(rows[0].total).toBe(1120);
  });

  it('excludes order quotes from awaitingCustomer once the order has moved past placed (e.g. pending_payment)', () => {
    const rows = groupQuoteLines([
      line({
        id: 'pending-pay-line',
        order: { id: 'o-pp', orderNumber: 'FW-1A297D32F88', status: 'pending_payment', reviewStage: 'quote_sent', totalAmount: 5571.39 },
        quoteGroupId: 'g-pp',
        status: 'sent',
        sentAt: '2026-12-20T06:00:00Z',
        calculatedPrice: 4687.62,
      }),
      line({
        id: 'placed-sent-line',
        order: { id: 'o-ps', orderNumber: 'FW-1A29855CF33', status: 'placed', reviewStage: 'quote_sent', totalAmount: 1390.18 },
        quoteGroupId: 'g-ps',
        status: 'sent',
        sentAt: '2026-12-21T06:00:00Z',
        calculatedPrice: 1008.19,
      }),
    ]);

    const pending = awaitingCustomer(rows);
    expect(pending).toHaveLength(1);
    expect(pending[0].orderNumber).toBe('FW-1A29855CF33');
    expect(pending[0].total).toBe(1390.18);
  });

  it('an order nobody has quoted yet needs a quote, not "accepted"', () => {
    const order = { id: 'o1', orderNumber: 'FW-1A139B59292', reviewStage: 'needs_quote' };
    const rows = groupQuoteLines([
      line({ id: 'a', order, status: 'accepted' }),
      line({ id: 'b', order, status: 'accepted' }),
    ]);
    expect(rows[0].status).toBe('needs_quote');
    expect(rows[0].superseded).toBe(0);
    expect(needsStaffQuote(rows)).toHaveLength(1);
    expect(awaitingCustomer(rows)).toHaveLength(0);
  });

  it('excludes lines on unsubmitted pre-checkout orders (model_confirmed) (#646)', () => {
    const draftOrder = { id: 'o-draft', orderNumber: 'FW-1A287C278F7', status: 'model_confirmed', reviewBeforePayment: true, reviewStage: null };
    const placedOrder = { id: 'o-placed', orderNumber: 'FW-PLACED', status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote' };
    const rows = groupQuoteLines([
      line({ id: 'draft-line', order: draftOrder, status: 'accepted', calculatedPrice: 1108.61 }),
      line({ id: 'placed-line', order: placedOrder, status: 'accepted', calculatedPrice: 500 }),
      line({ id: 'standalone', order: null, quoteGroupId: 'g-standalone', status: 'sent', sentAt: '2026-12-18T05:00:00Z' }),
    ]);
    expect(rows.map((r) => r.orderNumber ?? r.key)).toEqual(['FW-PLACED', 'quote:g-standalone']);
    expect(rows.some((r) => r.orderNumber === 'FW-1A287C278F7')).toBe(false);
  });
});
