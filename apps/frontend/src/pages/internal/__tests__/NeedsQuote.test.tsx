import { describe, it, expect, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

// Without email (#395) the app itself tells staff which submitted orders need
// a quote. Since #433 a submitted order lives in All Quotes until the
// customer accepts it; Orders and Active Orders list only real orders.
const base = { deliveryMethod: 'pickup', paymentMethod: 'pay_later', subtotal: 0, taxAmount: 0, estimatedDays: 3,
  placedAt: '2026-10-16T05:00:00Z', updatedAt: '2026-10-16T05:00:00Z', items: [], customer: { id: 'c', name: 'Asha', email: 'a@x.in' } };
const orders = [
  { ...base, id: 'o1', orderNumber: 'FW-NEW', status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote', totalAmount: 900 },
  { ...base, id: 'o2', orderNumber: 'FW-SENT', status: 'placed', reviewBeforePayment: true, reviewStage: 'quote_sent', totalAmount: 900 },
  { ...base, id: 'o3', orderNumber: 'FW-PROD', status: 'in_production', reviewBeforePayment: false, reviewStage: null, totalAmount: 500 },
];
const line = (id: string, over: object) => ({
  id, customer: { name: 'Asha' }, project: null, calculatedPrice: 100, quantity: 1, createdAt: '2026-10-16T05:00:00Z',
  material: { name: 'PLA' }, status: 'accepted', ...over,
});
// FW-NEW: the customer's own prices only. FW-SENT: their price plus the
// two-part quote staff sent, which replaces it.
const quotes = [
  line('n1', { order: { id: 'o1', orderNumber: 'FW-NEW', reviewStage: 'needs_quote' } }),
  line('s0', { order: { id: 'o2', orderNumber: 'FW-SENT', reviewStage: 'quote_sent' } }),
  line('s1', { order: { id: 'o2', orderNumber: 'FW-SENT', reviewStage: 'quote_sent' }, quoteGroupId: 'g', status: 'sent', sentAt: '2026-10-16T06:00:00Z', calculatedPrice: 184.46 }),
  line('s2', { order: { id: 'o2', orderNumber: 'FW-SENT', reviewStage: 'quote_sent' }, quoteGroupId: 'g', status: 'sent', sentAt: '2026-10-16T06:00:00Z', calculatedPrice: 306.17 }),
];

vi.mock('@/hooks/useInternalData', () => ({
  useOrdersQuery: () => ({ data: orders, isLoading: false, error: null }),
  useWorkQueueOrdersQuery: () => ({ data: { orders, total: orders.length }, isLoading: false, isError: false }),
  useNeedsQuoteOrdersQuery: () => ({
    data: orders.filter(
      (o) => o.reviewBeforePayment === true && o.status === 'placed' && (o.reviewStage === 'needs_quote' || o.reviewStage === 'quote_rejected')
    ),
    isLoading: false,
    error: null,
  }),
  useAwaitingCheckoutOrdersQuery: () => ({ data: [], isLoading: false, error: null }),
  useQuotesQuery: () => ({ data: quotes, isLoading: false, error: null }),
  useFollowUpsQuery: () => ({
    data: { items: [], thresholdBusinessDays: 3, needsFollowUp: 0, truncated: false }, isLoading: false, isError: false,
  }),
}));

import InternalOrdersList from '../InternalOrdersList';
import InternalDashboard from '../InternalDashboard';
import InternalQuotesList from '../InternalQuotesList';
import { buildNeedsQuoteRows, filterNeedsQuoteOrders, groupQuoteLines, isSubmittedOrderNeedingQuote } from '@/lib/quoteRows';

describe('submitted orders waiting for a quote', () => {
  it('Orders list: only real orders; in-review ones are counted and point to All Quotes', () => {
    render(<MemoryRouter><InternalOrdersList /></MemoryRouter>);
    expect(screen.getByText('FW-PROD')).toBeInTheDocument();
    expect(screen.queryByText('FW-NEW')).not.toBeInTheDocument();
    expect(screen.queryByText('FW-SENT')).not.toBeInTheDocument();
    const inReview = screen.getByTestId('orders-in-quote-loop');
    expect(inReview).toHaveAttribute('href', '/dashboard/quotes?filter=needs_quote');
    expect(inReview).toHaveTextContent('Need a quote');
    expect(inReview).toHaveTextContent('1');
  });

  it('old ?filter=needs_quote links on Orders open All Quotes', () => {
    render(
      <MemoryRouter initialEntries={['/dashboard/orders?filter=needs_quote']}>
        <Routes>
          <Route path="/dashboard/orders" element={<InternalOrdersList />} />
          <Route path="/dashboard/quotes" element={<InternalQuotesList />} />
        </Routes>
      </MemoryRouter>
    );
    expect(screen.getByText('Order FW-NEW')).toBeInTheDocument();
    expect(screen.queryByText('Order FW-SENT')).not.toBeInTheDocument();
  });

  it('All Quotes: one row per submitted order, with its stage', () => {
    render(<MemoryRouter><InternalQuotesList /></MemoryRouter>);
    const rows = screen.getAllByRole('row').slice(1);
    expect(rows).toHaveLength(2);
    const sent = screen.getByText('Order FW-SENT').closest('tr')!;
    expect(within(sent).getByTestId('review-stage-quote_sent')).toBeInTheDocument();
    expect(within(sent).getByText('2 parts')).toBeInTheDocument(); // the customer's own price is replaced
    expect(within(sent).getByText('₹490.63')).toBeInTheDocument();
    expect(screen.getByText('Order FW-SENT')).toHaveAttribute('href', '/dashboard/orders/o2');
    const fresh = screen.getByText('Order FW-NEW').closest('tr')!;
    expect(within(fresh).getByTestId('review-stage-needs_quote')).toBeInTheDocument();
  });

  it('All Quotes: hides unsubmitted model_confirmed draft orders so they never appear as Accepted (#646)', () => {
    const draftLine = line('draft-1', {
      order: { id: 'o-draft', orderNumber: 'FW-1A287C278F7', status: 'model_confirmed', reviewBeforePayment: true, reviewStage: null },
      status: 'accepted',
      calculatedPrice: 1108.61,
    });
    quotes.push(draftLine);
    try {
      render(<MemoryRouter><InternalQuotesList /></MemoryRouter>);
      expect(screen.queryByText('Order FW-1A287C278F7')).not.toBeInTheDocument();
      expect(screen.getByTestId('quotes-requests-count')).toHaveTextContent(/^2$/);
    } finally {
      quotes.pop();
    }
  });

  it('Today: needs-a-quote block opens All Quotes; the sent quote counts as with the customer; in-review orders are not on the floor', () => {
    render(<MemoryRouter><InternalDashboard /></MemoryRouter>);
    const block = screen.getByTestId('today-needs-quote');
    expect(screen.getByTestId('today-needs-quote-count')).toHaveTextContent(/^1$/);
    expect(within(block).getByText('FW-NEW')).toHaveAttribute('href', '/dashboard/orders/o1');
    expect(within(block).getByRole('link', { name: /view all 1/i })).toHaveAttribute('href', '/dashboard/quotes?filter=needs_quote');
    expect(within(block).queryByText('FW-SENT')).not.toBeInTheDocument();
    // The quote with the customer is in the pipeline (was "0", #433):
    // rupees, two decimals (#584); was rounded to '₹491'.
    expect(screen.getByTestId('dashboard-pipeline-value')).toHaveTextContent(/^₹490\.63$/);
    // On the floor: only the order in production.
    const floor = screen.getByTestId('today-floor');
    expect(within(floor).getByText('FW-PROD')).toHaveAttribute('href', '/dashboard/orders/o3');
    expect(within(floor).queryByText('FW-NEW')).not.toBeInTheDocument();
    expect(within(floor).queryByText('FW-SENT')).not.toBeInTheDocument();
  });

  it('All Quotes: Parts quoted KPI sums grouped rows lines and respects the Needs a quote only filter (#620)', async () => {
    const user = userEvent.setup();
    const extraLines = [
      line('n2a', { order: { id: 'o4', orderNumber: 'FW-NEW-2', reviewStage: 'needs_quote' } }),
      line('n2b', { order: { id: 'o4', orderNumber: 'FW-NEW-2', reviewStage: 'needs_quote' } }),
    ];
    // Since #618 the "Needs a quote only" filter takes its orders from the
    // canonical needs-quote list, so FW-NEW-2 must be a real waiting order too.
    const extraOrder = { ...base, id: 'o4', orderNumber: 'FW-NEW-2', status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote', totalAmount: 900 };
    quotes.push(...extraLines);
    orders.push(extraOrder);
    try {
      render(
        <MemoryRouter initialEntries={['/dashboard/quotes']}>
          <InternalQuotesList />
        </MemoryRouter>
      );

      const requestsCount = screen.getByTestId('quotes-requests-count');
      const partsCount = screen.getByTestId('quotes-parts-quoted');

      // Unfiltered: 3 requests (FW-NEW: 1 part, FW-SENT: 2 current parts + 1 superseded s0 excluded, FW-NEW-2: 2 parts) => 5 parts quoted (not 6 raw lines).
      expect(requestsCount).toHaveTextContent(/^3$/);
      expect(partsCount).toHaveTextContent(/^5$/);

      // Enable "Needs a quote only" -> excludes FW-SENT's 2 parts, leaving 2 requests / 3 parts.
      const toggle = screen.getByTestId('filter-needs-quote');
      await user.click(toggle);
      expect(requestsCount).toHaveTextContent(/^2$/);
      expect(partsCount).toHaveTextContent(/^3$/);

      // Clear filter -> restores unfiltered grouped-row parts total (5).
      await user.click(toggle);
      expect(requestsCount).toHaveTextContent(/^3$/);
      expect(partsCount).toHaveTextContent(/^5$/);
    } finally {
      quotes.splice(quotes.length - extraLines.length, extraLines.length);
      orders.splice(orders.indexOf(extraOrder), 1);
    }
  });
});

describe('canonical needs-a-quote rule across Dashboard, Orders, and All Quotes (#618)', () => {
  const canonicalScenarioOrders = [
    // 1. needs_quote order (with 1 quote line) -> INCLUDED
    { ...base, id: 'ord-nq', orderNumber: 'FW-NQ-1', status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote', totalAmount: 900 },
    // 2. quote_rejected order -> INCLUDED
    { ...base, id: 'ord-rej', orderNumber: 'FW-REJ-2', status: 'placed', reviewBeforePayment: true, reviewStage: 'quote_rejected', totalAmount: 1200 },
    // 3. quote_sent order -> EXCLUDED
    { ...base, id: 'ord-sent', orderNumber: 'FW-SENT-3', status: 'placed', reviewBeforePayment: true, reviewStage: 'quote_sent', totalAmount: 1500 },
    // 4. normal in-production order -> EXCLUDED
    { ...base, id: 'ord-prod', orderNumber: 'FW-PROD-4', status: 'in_production', reviewBeforePayment: false, reviewStage: null, totalAmount: 700 },
    // 5. matching order WITHOUT any quote lines -> INCLUDED
    { ...base, id: 'ord-nolines', orderNumber: 'FW-NOLINES-5', status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote', totalAmount: 450 },
    // 6. matching order WITH multiple quote lines -> INCLUDED ONCE
    { ...base, id: 'ord-multi', orderNumber: 'FW-MULTI-6', status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote', totalAmount: 800 },
    // 7. submitted order with customer-owned lines + rejected staff-sent line -> INCLUDED ONCE
    { ...base, id: 'ord-mixed', orderNumber: 'FW-MIXED-7', status: 'placed', reviewBeforePayment: true, reviewStage: 'quote_rejected', totalAmount: 950 },
    // 8. pre-checkout draft -> EXCLUDED
    { ...base, id: 'ord-draft', orderNumber: 'FW-DRAFT-8', status: 'model_confirmed', reviewBeforePayment: true, reviewStage: 'needs_quote', totalAmount: 300 },
    // 9. cancelled and delivered orders -> EXCLUDED
    { ...base, id: 'ord-canc', orderNumber: 'FW-CANC-9', status: 'cancelled', reviewBeforePayment: true, reviewStage: 'needs_quote', totalAmount: 200 },
    { ...base, id: 'ord-deliv', orderNumber: 'FW-DELIV-10', status: 'delivered', reviewBeforePayment: true, reviewStage: 'quote_rejected', totalAmount: 250 },
    // Duplicate order ID -> deduplicated
    { ...base, id: 'ord-nq', orderNumber: 'FW-NQ-1', status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote', totalAmount: 900 },
  ];

  const scenarioQuoteLines = [
    line('ql-1', { order: { id: 'ord-nq', orderNumber: 'FW-NQ-1', status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote' } }),
    line('ql-2', { order: { id: 'ord-rej', orderNumber: 'FW-REJ-2', status: 'placed', reviewBeforePayment: true, reviewStage: 'quote_rejected' }, status: 'rejected', sentAt: '2026-10-16T06:00:00Z' }),
    line('ql-3', { order: { id: 'ord-sent', orderNumber: 'FW-SENT-3', status: 'placed', reviewBeforePayment: true, reviewStage: 'quote_sent' }, quoteGroupId: 'gs', status: 'sent', sentAt: '2026-10-16T06:00:00Z' }),
    line('ql-4a', { order: { id: 'ord-multi', orderNumber: 'FW-MULTI-6', status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote' } }),
    line('ql-4b', { order: { id: 'ord-multi', orderNumber: 'FW-MULTI-6', status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote' } }),
    line('ql-4c', { order: { id: 'ord-multi', orderNumber: 'FW-MULTI-6', status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote' } }),
    line('ql-5a', { order: { id: 'ord-mixed', orderNumber: 'FW-MIXED-7', status: 'placed', reviewBeforePayment: true, reviewStage: 'quote_rejected' }, status: 'accepted', sentAt: null }),
    line('ql-5b', { order: { id: 'ord-mixed', orderNumber: 'FW-MIXED-7', status: 'placed', reviewBeforePayment: true, reviewStage: 'quote_rejected' }, quoteGroupId: 'gm', status: 'rejected', sentAt: '2026-10-16T06:00:00Z' }),
    // Standalone quote (no order) -> EXCLUDED
    line('ql-standalone', { order: null, quoteGroupId: 'g-only', status: 'sent', sentAt: '2026-10-16T06:00:00Z' }),
  ];

  it('agrees across Dashboard, Orders KPI, and All Quotes for all 9 canonical scenarios', () => {
    const canonical = filterNeedsQuoteOrders(canonicalScenarioOrders);
    expect(canonical.map((o) => o.id)).toEqual(['ord-nq', 'ord-rej', 'ord-nolines', 'ord-multi', 'ord-mixed']);
    expect(isSubmittedOrderNeedingQuote(canonicalScenarioOrders[2])).toBe(false); // quote_sent

    const allGrouped = groupQuoteLines(scenarioQuoteLines as never);
    const needsQuoteRows = buildNeedsQuoteRows(canonicalScenarioOrders, allGrouped);
    expect(needsQuoteRows).toHaveLength(5);
    expect(needsQuoteRows.map((r) => r.href)).toEqual([
      '/dashboard/orders/ord-nq',
      '/dashboard/orders/ord-rej',
      '/dashboard/orders/ord-nolines',
      '/dashboard/orders/ord-multi',
      '/dashboard/orders/ord-mixed',
    ]);

    // Swap dataset into the live query mocks cleanly
    orders.splice(0, orders.length, ...(canonicalScenarioOrders as typeof orders));
    quotes.splice(0, quotes.length, ...(scenarioQuoteLines as typeof quotes));

    const { unmount: unmountDash } = render(<MemoryRouter><InternalDashboard /></MemoryRouter>);
    expect(screen.getByTestId('today-needs-quote-count')).toHaveTextContent(/^5$/);
    expect(within(screen.getByTestId('today-needs-quote')).getByRole('link', { name: /view all 5/i }))
      .toHaveAttribute('href', '/dashboard/quotes?filter=needs_quote');
    unmountDash();

    const { unmount: unmountOrders } = render(<MemoryRouter><InternalOrdersList /></MemoryRouter>);
    const inReview = screen.getByTestId('orders-in-quote-loop');
    expect(inReview).toHaveAttribute('href', '/dashboard/quotes?filter=needs_quote');
    expect(inReview).toHaveTextContent('Need a quote');
    expect(inReview).toHaveTextContent('5');
    unmountOrders();

    render(
      <MemoryRouter initialEntries={['/dashboard/quotes?filter=needs_quote']}>
        <InternalQuotesList />
      </MemoryRouter>
    );
    const tableRows = screen.getAllByRole('row').slice(1);
    expect(tableRows).toHaveLength(5);
    expect(screen.getByText('Order FW-NQ-1')).toHaveAttribute('href', '/dashboard/orders/ord-nq');
    expect(screen.getByText('Order FW-REJ-2')).toHaveAttribute('href', '/dashboard/orders/ord-rej');
    expect(screen.getByText('Order FW-NOLINES-5')).toHaveAttribute('href', '/dashboard/orders/ord-nolines');
    expect(screen.getByText('Order FW-MULTI-6')).toHaveAttribute('href', '/dashboard/orders/ord-multi');
    expect(screen.getByText('Order FW-MIXED-7')).toHaveAttribute('href', '/dashboard/orders/ord-mixed');
    expect(screen.queryByText('Order FW-SENT-3')).not.toBeInTheDocument();
    expect(screen.queryByText('Order FW-DRAFT-8')).not.toBeInTheDocument();
    expect(screen.queryByText('Order FW-CANC-9')).not.toBeInTheDocument();
    expect(screen.queryByText('Order FW-DELIV-10')).not.toBeInTheDocument();
  });

  it('Today: shows needs-quote orders even when zero sent quotes exist', () => {
    const prevOrders = [...orders];
    const prevQuotes = [...quotes];
    try {
      orders.splice(
        0,
        orders.length,
        { ...base, id: 'nq1', orderNumber: 'FW-NQ-A', status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote', totalAmount: 0 },
        { ...base, id: 'nq2', orderNumber: 'FW-NQ-B', status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote', totalAmount: 0 },
        { ...base, id: 'nq3', orderNumber: 'FW-NQ-C', status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote', totalAmount: 0 },
      );
      quotes.splice(0, quotes.length);

      render(<MemoryRouter><InternalDashboard /></MemoryRouter>);
      const block = screen.getByTestId('today-needs-quote');
      expect(screen.getByTestId('today-needs-quote-count')).toHaveTextContent(/^3$/);
      expect(within(block).getByRole('link', { name: /view all 3/i })).toHaveAttribute('href', '/dashboard/quotes?filter=needs_quote');
      expect(screen.getByTestId('dashboard-pipeline-value')).toHaveTextContent(/^₹0\.00$/);
      expect(within(block).getByText('FW-NQ-A')).toHaveAttribute('href', '/dashboard/orders/nq1');
      expect(within(block).getByText('FW-NQ-B')).toHaveAttribute('href', '/dashboard/orders/nq2');
      expect(within(block).getByText('FW-NQ-C')).toHaveAttribute('href', '/dashboard/orders/nq3');
    } finally {
      orders.splice(0, orders.length, ...prevOrders);
      quotes.splice(0, quotes.length, ...prevQuotes);
    }
  });
});
