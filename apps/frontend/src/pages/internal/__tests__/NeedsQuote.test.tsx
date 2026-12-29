import { describe, it, expect, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

// Without email (#395) the app itself tells staff which submitted orders need
// a quote. Since task 1537 every request, submitted or checked out, is one row
// on Orders & quotes, and the needs-a-quote ones are its Needs a quote tab.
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
import { filterNeedsQuoteOrders, isSubmittedOrderNeedingQuote } from '@/lib/quoteRows';

const bodyRows = () => screen.getAllByRole('row').slice(1);

describe('submitted orders waiting for a quote', () => {
  it('Orders & quotes: every request is one row, in-review ones with their stage', () => {
    render(<MemoryRouter><InternalOrdersList /></MemoryRouter>);
    expect(bodyRows()).toHaveLength(3);
    expect(within(screen.getByText('FW-NEW').closest('tr')!).getByTestId('review-stage-needs_quote')).toBeInTheDocument();
    expect(within(screen.getByText('FW-SENT').closest('tr')!).getByTestId('review-stage-quote_sent')).toBeInTheDocument();
    expect(screen.getByText('FW-PROD')).toHaveAttribute('href', '/dashboard/orders/o3');
    expect(screen.getByTestId('tab-count-needs_quote')).toHaveTextContent(/^1$/);
  });

  it('old ?filter=needs_quote links open the Needs a quote tab', () => {
    render(
      <MemoryRouter initialEntries={['/dashboard/orders?filter=needs_quote']}>
        <Routes>
          <Route path="/dashboard/orders" element={<InternalOrdersList />} />
        </Routes>
      </MemoryRouter>
    );
    expect(screen.getByTestId('tab-needs_quote')).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('FW-NEW')).toBeInTheDocument();
    expect(screen.queryByText('FW-SENT')).not.toBeInTheDocument();
  });

  it('the sent quote replaces the customer\'s own price in the total', () => {
    render(<MemoryRouter initialEntries={['/dashboard/orders?stage=quote_sent']}><InternalOrdersList /></MemoryRouter>);
    expect(bodyRows()).toHaveLength(1);
    const sent = screen.getByText('FW-SENT').closest('tr')!;
    expect(within(sent).getByText('₹490.63')).toBeInTheDocument();
    expect(screen.getByText('FW-SENT')).toHaveAttribute('href', '/dashboard/orders/o2');
  });

  it('hides unsubmitted model_confirmed draft orders so they never appear as a request (#646)', () => {
    const draftLine = line('draft-1', {
      order: { id: 'o-draft', orderNumber: 'FW-1A287C278F7', status: 'model_confirmed', reviewBeforePayment: true, reviewStage: null },
      status: 'accepted',
      calculatedPrice: 1108.61,
    });
    quotes.push(draftLine);
    try {
      render(<MemoryRouter><InternalOrdersList /></MemoryRouter>);
      expect(screen.queryByText('FW-1A287C278F7')).not.toBeInTheDocument();
      expect(screen.getByTestId('tab-count-open')).toHaveTextContent(/^3$/);
    } finally {
      quotes.pop();
    }
  });

  it('Today: needs-a-quote block opens the Needs a quote tab; the sent quote counts as with the customer; in-review orders are not on the floor', () => {
    render(<MemoryRouter><InternalDashboard /></MemoryRouter>);
    const block = screen.getByTestId('today-needs-quote');
    expect(screen.getByTestId('today-needs-quote-count')).toHaveTextContent(/^1$/);
    expect(within(block).getByText('FW-NEW')).toHaveAttribute('href', '/dashboard/orders/o1');
    expect(within(block).getByRole('link', { name: /view all 1/i })).toHaveAttribute('href', '/dashboard/orders?stage=needs_quote');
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
});

describe('canonical needs-a-quote rule across Today and Orders & quotes (#618)', () => {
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
    // Standalone quote (no order) -> a walk-in, under Quote sent, not Needs a quote
    line('ql-standalone', { order: null, quoteGroupId: 'g-only', status: 'sent', sentAt: '2026-10-16T06:00:00Z' }),
  ];

  it('agrees across Today and the Needs a quote tab for all 9 canonical scenarios', () => {
    const canonical = filterNeedsQuoteOrders(canonicalScenarioOrders);
    expect(canonical.map((o) => o.id)).toEqual(['ord-nq', 'ord-rej', 'ord-nolines', 'ord-multi', 'ord-mixed']);
    expect(isSubmittedOrderNeedingQuote(canonicalScenarioOrders[2])).toBe(false); // quote_sent

    // Swap dataset into the live query mocks cleanly
    orders.splice(0, orders.length, ...(canonicalScenarioOrders as typeof orders));
    quotes.splice(0, quotes.length, ...(scenarioQuoteLines as typeof quotes));

    const { unmount: unmountDash } = render(<MemoryRouter><InternalDashboard /></MemoryRouter>);
    expect(screen.getByTestId('today-needs-quote-count')).toHaveTextContent(/^5$/);
    expect(within(screen.getByTestId('today-needs-quote')).getByRole('link', { name: /view all 5/i }))
      .toHaveAttribute('href', '/dashboard/orders?stage=needs_quote');
    unmountDash();

    render(
      <MemoryRouter initialEntries={['/dashboard/orders?stage=needs_quote']}>
        <InternalOrdersList />
      </MemoryRouter>
    );
    expect(screen.getByTestId('tab-count-needs_quote')).toHaveTextContent(/^5$/);
    expect(bodyRows()).toHaveLength(5);
    expect(screen.getByText('FW-NQ-1')).toHaveAttribute('href', '/dashboard/orders/ord-nq');
    expect(screen.getByText('FW-REJ-2')).toHaveAttribute('href', '/dashboard/orders/ord-rej');
    expect(screen.getByText('FW-NOLINES-5')).toHaveAttribute('href', '/dashboard/orders/ord-nolines');
    expect(screen.getByText('FW-MULTI-6')).toHaveAttribute('href', '/dashboard/orders/ord-multi');
    expect(screen.getByText('FW-MIXED-7')).toHaveAttribute('href', '/dashboard/orders/ord-mixed');
    expect(screen.queryByText('FW-SENT-3')).not.toBeInTheDocument();
    expect(screen.queryByText('FW-DRAFT-8')).not.toBeInTheDocument();
    expect(screen.queryByText('FW-CANC-9')).not.toBeInTheDocument();
    expect(screen.queryByText('FW-DELIV-10')).not.toBeInTheDocument();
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
