import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

// The staff Today page (dashboard home): a work queue in the order to work it.
// Every count reads what the server decided; a failed load reads "?", never 0.

const q = vi.hoisted(() => ({
  orders: { data: [] as any[], isLoading: false, isError: false, refetch: vi.fn() },
  needsQuote: { data: [] as any[] | undefined, isLoading: false, isError: false, refetch: vi.fn() },
  quotes: { data: [] as any[], isLoading: false, isError: false, refetch: vi.fn() },
  ordersTotal: undefined as number | undefined,
}));

vi.mock('@/hooks/useInternalData', () => ({
  WORK_QUEUE_LIMIT: 500,
  useWorkQueueOrdersQuery: () => ({
    ...q.orders,
    data: q.orders.data === undefined ? undefined : { orders: q.orders.data, total: q.ordersTotal ?? q.orders.data.length },
  }),
  useNeedsQuoteOrdersQuery: () => q.needsQuote,
  useQuotesQuery: () => q.quotes,
  useFollowUpsQuery: () => ({
    data: { items: [], thresholdBusinessDays: 3, needsFollowUp: 0, truncated: false }, isLoading: false, isError: false,
  }),
}));

import InternalDashboard from '../InternalDashboard';

const daysAgo = (n: number) => new Date(Date.now() - n * 86_400_000).toISOString();
const order = (over: Record<string, any>) => ({
  id: over.id, orderNumber: `FW-${over.id}`, status: 'confirmed', reviewStage: null, productionBlockedReason: null,
  totalAmount: 1180, placedAt: daysAgo(2), estimatedDays: 7, customer: { name: `Customer ${over.id}` }, items: [{ id: 'i' }],
  ...over,
});
const review = (over: Record<string, any>) => order({
  status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote', productionBlockedReason: 'submitted for review', ...over,
});

const renderToday = () => render(<MemoryRouter><InternalDashboard /></MemoryRouter>);

beforeEach(() => {
  q.orders = { data: [], isLoading: false, isError: false, refetch: vi.fn() };
  q.needsQuote = { data: [], isLoading: false, isError: false, refetch: vi.fn() };
  q.quotes = { data: [], isLoading: false, isError: false, refetch: vi.fn() };
  q.ordersTotal = undefined;
});

describe('Today: the work queue', () => {
  it('needs a quote: oldest first, how many parts still need a price, and a rejected quote asks for a revision', () => {
    q.needsQuote.data = [
      review({ id: 'new', placedAt: daysAgo(1), items: [{ id: 'a', totalPrice: 0 }, { id: 'b', totalPrice: 500 }] }),
      review({ id: 'old', placedAt: daysAgo(4), items: [{ id: 'c', totalPrice: 0 }] }),
      review({ id: 'rej', placedAt: daysAgo(2), reviewStage: 'quote_rejected' }),
    ];
    renderToday();
    const block = screen.getByTestId('today-needs-quote');
    expect(screen.getByTestId('today-needs-quote-count')).toHaveTextContent(/^3$/);
    expect(within(block).getAllByRole('link', { name: /^FW-/ }).map((a) => a.textContent)).toEqual(['FW-old', 'FW-rej', 'FW-new']);
    expect(within(block).getByText('1 of 2 parts needs a price')).toBeInTheDocument();
    expect(within(block).getByRole('link', { name: 'Revise quote for FW-rej' })).toHaveAttribute('href', '/dashboard/orders/rej');
    expect(within(block).getByRole('link', { name: 'Build quote for FW-old' })).toHaveAttribute('href', '/dashboard/orders/old');
    expect(within(block).getByText(/Oldest waiting 4 days/)).toBeInTheDocument();
  });

  it('ready for production lists only what the server lets through, and opens the order to send it', () => {
    q.orders.data = [
      order({ id: 'paid' }),
      order({ id: 'unpaid', productionBlockedReason: 'no payment is recorded yet' }),
      order({ id: 'sent', status: 'in_production', sentToProductionAt: daysAgo(1) }),
      review({ id: 'inreview' }),
    ];
    renderToday();
    const block = screen.getByTestId('today-ready');
    expect(screen.getByTestId('today-ready-count')).toHaveTextContent(/^1$/);
    expect(within(block).getByRole('link', { name: 'Send to production for FW-paid' })).toHaveAttribute('href', '/dashboard/orders/paid');
    expect(within(block).queryByText('FW-unpaid')).not.toBeInTheDocument();
    expect(within(block).queryByText('FW-inreview')).not.toBeInTheDocument();
  });

  it('record a payment: placed bank-transfer / Pay Later orders, not accepted quotes or review orders', () => {
    const blocked = 'paid by bank transfer and no payment is recorded yet';
    q.orders.data = [
      order({ id: 'bank', status: 'placed', productionBlockedReason: blocked }),
      order({ id: 'accepted', status: 'quote_approved', productionBlockedReason: blocked }),
      review({ id: 'inreview' }),
    ];
    renderToday();
    const block = screen.getByTestId('today-payment');
    expect(screen.getByTestId('today-payment-count')).toHaveTextContent(/^1$/);
    expect(within(block).getByRole('link', { name: 'Record payment for FW-bank' })).toHaveAttribute('href', '/dashboard/orders/bank');
    expect(within(block).queryByText('FW-accepted')).not.toBeInTheDocument();
    // Orders in work counts ALL awaiting_payment orders (both placed and accepted quotes)
    const ordersInWorkCard = screen.getByText('Orders in work').parentElement!;
    expect(ordersInWorkCard).toHaveTextContent(/^2/);
  });

  it('says so when more open orders exist than were loaded', () => {
    q.orders.data = [order({ id: 'a' })];
    q.ordersTotal = 501;
    renderToday();
    expect(screen.getByTestId('today-truncated')).toHaveTextContent('More than 500 open orders');
  });

  it('on the floor: one column per stage, and a late order says so', () => {
    q.orders.data = [
      order({ id: 'late', status: 'in_production', placedAt: daysAgo(20), sentToProductionAt: daysAgo(15), estimatedDays: 7 }),
      order({ id: 'qc', status: 'quality_check' }),
      order({ id: 'ship', status: 'shipped', placedAt: daysAgo(20) }),
      order({ id: 'done', status: 'delivered' }),
    ];
    renderToday();
    expect(screen.getByTestId('today-floor-count')).toHaveTextContent(/^3$/);
    expect(within(screen.getByTestId('today-floor')).getByText('1 past the promised date')).toBeInTheDocument();
    expect(within(screen.getByTestId('floor-in_production')).getByText(/was due/)).toBeInTheDocument();
    expect(within(screen.getByTestId('floor-shipped')).queryByText(/was due/)).not.toBeInTheDocument();
    expect(screen.queryByText('FW-done')).not.toBeInTheDocument();
  });

  it('empty blocks say so in a sentence', () => {
    renderToday();
    expect(screen.getByText('No submitted orders are waiting for a quote.')).toBeInTheDocument();
    expect(screen.getByText('Nothing paid is waiting to be sent to production.')).toBeInTheDocument();
    expect(screen.getByText('Nothing is in production or with the courier.')).toBeInTheDocument();
    expect(screen.getByText('No placed order is waiting for a payment to be recorded.')).toBeInTheDocument();
  });
});

describe('Today: loading and failures never read as zero', () => {
  it('a failed load shows "?" and a retry, not 0', () => {
    q.orders = { data: undefined as any, isLoading: false, isError: true, refetch: vi.fn() };
    q.needsQuote = { data: undefined, isLoading: false, isError: true, refetch: vi.fn() };
    q.quotes = { data: undefined as any, isLoading: false, isError: true, refetch: vi.fn() };
    renderToday();
    for (const id of ['today-needs-quote-count', 'today-payment-count', 'today-ready-count', 'today-floor-count']) {
      expect(screen.getByTestId(id)).toHaveTextContent(/^\?$/);
    }
    expect(screen.getByTestId('dashboard-pipeline-value')).toHaveTextContent(/^\?$/);
    expect(screen.queryByText('No submitted orders are waiting for a quote.')).not.toBeInTheDocument();
    fireEvent.click(within(screen.getByTestId('today-ready')).getByRole('button', { name: /try again/i }));
    expect(q.orders.refetch).toHaveBeenCalled();
  });

  it('if only the needs-quote list fails, the same rule runs over the orders list', () => {
    q.needsQuote = { data: undefined, isLoading: false, isError: true, refetch: vi.fn() };
    q.orders.data = [review({ id: 'nq' }), order({ id: 'paid' })];
    renderToday();
    expect(screen.getByTestId('today-needs-quote-count')).toHaveTextContent(/^1$/);
    expect(within(screen.getByTestId('today-needs-quote')).getByText('FW-nq')).toBeInTheDocument();
  });

  it('while loading, counts show a dash, not 0', () => {
    q.orders = { data: undefined as any, isLoading: true, isError: false, refetch: vi.fn() };
    q.needsQuote = { data: undefined, isLoading: true, isError: false, refetch: vi.fn() };
    renderToday();
    expect(screen.getByTestId('today-needs-quote-count')).toHaveTextContent(/^–$/);
    expect(screen.getByTestId('today-ready-count')).toHaveTextContent(/^–$/);
  });
});
