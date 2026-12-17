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
  { ...base, id: 'o3', orderNumber: 'FW-PROD', status: 'in_production', reviewStage: null, totalAmount: 500 },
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
  useAwaitingCheckoutOrdersQuery: () => ({ data: [], isLoading: false, error: null }),
  useQuotesQuery: () => ({ data: quotes, isLoading: false, error: null }),
  useFollowUpsQuery: () => ({
    data: { items: [], thresholdBusinessDays: 3, needsFollowUp: 0, truncated: false }, isLoading: false, isError: false,
  }),
}));

import InternalOrdersList from '../InternalOrdersList';
import InternalDashboard from '../InternalDashboard';
import InternalQuotesList from '../InternalQuotesList';

describe('submitted orders waiting for a quote', () => {
  it('Orders list: only real orders; in-review ones are counted and point to All Quotes', () => {
    render(<MemoryRouter><InternalOrdersList /></MemoryRouter>);
    expect(screen.getByText('FW-PROD')).toBeInTheDocument();
    expect(screen.queryByText('FW-NEW')).not.toBeInTheDocument();
    expect(screen.queryByText('FW-SENT')).not.toBeInTheDocument();
    const inReview = screen.getByTestId('orders-in-quote-loop');
    expect(inReview).toHaveAttribute('href', '/dashboard/quotes');
    expect(inReview).toHaveTextContent('2');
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

  it('Dashboard: banner opens All Quotes; the sent quote is pending; in-review orders are not active orders', () => {
    render(<MemoryRouter><InternalDashboard /></MemoryRouter>);
    const banner = screen.getByTestId('needs-quote-banner');
    expect(banner).toHaveTextContent('1 submitted order needs a quote');
    expect(banner).toHaveAttribute('href', '/dashboard/quotes?filter=needs_quote');
    // Pending Quotes: the quote with the customer (was "0", #433).
    const pending = screen.getByText('Order FW-SENT').closest('a')!;
    expect(pending).toHaveAttribute('href', '/dashboard/orders/o2');
    expect(within(pending).getByText('₹490.63')).toBeInTheDocument();
    // pipeline value: rupees, two decimals (#584); was rounded to '₹491'
    expect(screen.getByTestId('dashboard-pipeline-value')).toHaveTextContent(/^₹490\.63$/);
    // Active Orders: only the order in production.
    expect(screen.getByText('FW-PROD').closest('a')).toHaveAttribute('href', '/dashboard/orders/o3');
    expect(screen.queryByText('FW-NEW')).not.toBeInTheDocument();
  });

  it('All Quotes: Parts quoted KPI sums grouped rows lines and respects the Needs a quote only filter (#620)', async () => {
    const user = userEvent.setup();
    const extraLines = [
      line('n2a', { order: { id: 'o4', orderNumber: 'FW-NEW-2', reviewStage: 'needs_quote' } }),
      line('n2b', { order: { id: 'o4', orderNumber: 'FW-NEW-2', reviewStage: 'needs_quote' } }),
    ];
    quotes.push(...extraLines);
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
    }
  });
});
