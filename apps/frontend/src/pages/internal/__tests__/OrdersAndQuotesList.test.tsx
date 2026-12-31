import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';

// Orders & quotes (task 1537): one row per request, a customer order or a
// walk-in staff quote, from submission to delivery. Tabs count with the same
// stage helper as Today; a count that couldn't load reads "?" or "–", never 0.

type Q = { data: any; isLoading: boolean; isError: boolean; refetch: ReturnType<typeof vi.fn> };
const q = vi.hoisted(() => ({
  workQueue: {} as Q,
  orders: {} as Q,
  needsQuote: {} as Q,
  awaiting: {} as Q,
  quotes: {} as Q,
  /** useQuotesQuery(true): includeSelfServeDrafts */
  drafts: {} as Q,
}));

vi.mock('@/hooks/useInternalData', () => ({
  useWorkQueueOrdersQuery: () => q.workQueue,
  useOrdersQuery: () => q.orders,
  useNeedsQuoteOrdersQuery: () => q.needsQuote,
  useAwaitingCheckoutOrdersQuery: () => q.awaiting,
  useQuotesQuery: (drafts?: boolean) => (drafts ? q.drafts : q.quotes),
}));

import InternalOrdersList from '../InternalOrdersList';

const daysAgo = (n: number) => new Date(Date.now() - n * 86_400_000).toISOString();
const order = (id: string, over: Record<string, unknown> = {}) => ({
  id, orderNumber: `FW-${id}`, status: 'confirmed', reviewStage: null, reviewBeforePayment: false,
  productionBlockedReason: null, totalAmount: 1180, placedAt: daysAgo(3), updatedAt: daysAgo(2),
  customer: { name: `Customer ${id}`, company: `Co ${id}` }, items: [{ id: `${id}-i`, totalPrice: 1000, materialName: 'PLA' }],
  ...over,
});
const review = (id: string, reviewStage: string, over: Record<string, unknown> = {}) =>
  order(id, { status: 'placed', reviewBeforePayment: true, reviewStage, productionBlockedReason: 'submitted for review', ...over });
const line = (id: string, over: Record<string, unknown> = {}) => ({
  id, customer: { name: 'Walk-in Wanda', company: 'Wanda Works' }, project: null, order: null, calculatedPrice: 250,
  quantity: 1, createdAt: daysAgo(1), material: { name: 'PETG' }, status: 'sent', sentAt: daysAgo(1), fileName: `${id}.stl`,
  ...over,
});

const ok = (data: any): Q => ({ data, isLoading: false, isError: false, refetch: vi.fn() });
const loading = (): Q => ({ data: undefined, isLoading: true, isError: false, refetch: vi.fn() });
const failed = (): Q => ({ data: undefined, isLoading: false, isError: true, refetch: vi.fn() });

// One request in every stage.
const open = [
  review('nq', 'needs_quote', { items: [{ id: 'a', totalPrice: 0 }, { id: 'b', totalPrice: 500 }] }),
  review('rej', 'quote_rejected'),
  review('sent', 'quote_sent'),
  order('acc', { status: 'quote_approved', reviewBeforePayment: true, productionBlockedReason: 'no payment yet' }),
  order('paid', { status: 'paid' }),
  order('prod', { status: 'in_production' }),
  order('qc', { status: 'quality_check' }),
  order('ship', { status: 'shipped' }),
];
const closed = [order('done', { status: 'delivered' }), order('canc', { status: 'cancelled' })];
const carts = [order('cart', { status: 'model_confirmed' })];
const walkIn = [line('w1', { quoteGroupId: 'g-walk' }), line('w2', { quoteGroupId: 'g-walk' })];

beforeEach(() => {
  q.workQueue = ok({ orders: open, total: open.length });
  q.orders = ok([...open, ...closed]);
  q.needsQuote = ok(open.filter((o) => o.reviewStage === 'needs_quote' || o.reviewStage === 'quote_rejected'));
  q.awaiting = ok(carts);
  q.quotes = ok(walkIn);
  q.drafts = ok([]);
});

function Where() {
  const loc = useLocation();
  return <p data-testid="where">{loc.pathname + loc.search}</p>;
}

const renderList = (path = '/dashboard/orders') =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/dashboard/orders" element={<><InternalOrdersList /><Where /></>} />
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>
  );

const bodyRows = () => screen.getAllByRole('row').slice(1);
const count = (tab: string) => screen.getByTestId(`tab-count-${tab}`).textContent;
const numbers = () => bodyRows().map((r) => within(r).getAllByRole('link')[0].textContent);

describe('Orders & quotes: tabs', () => {
  it('each tab count matches the rows that tab lists', async () => {
    const user = userEvent.setup();
    renderList();
    const expected: Record<string, number> = {
      // 8 open orders + the walk-in quote; not the 2 closed, not the cart.
      open: 9, needs_quote: 2, quote_sent: 2, awaiting_payment: 1, ready_for_production: 1, in_production: 2, shipped: 1, closed: 2,
    };
    for (const [tab, n] of Object.entries(expected)) {
      expect(count(tab), tab).toBe(String(n));
      await user.click(screen.getByTestId(`tab-${tab}`));
      expect(bodyRows(), tab).toHaveLength(n);
    }
  });

  it('?stage=needs_quote opens that tab', () => {
    renderList('/dashboard/orders?stage=needs_quote');
    expect(screen.getByTestId('tab-needs_quote')).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByTestId('tab-open')).toHaveAttribute('aria-selected', 'false');
    expect(numbers().sort()).toEqual(['FW-nq', 'FW-rej']);
    // Next action goes to the order page, where the quote is built.
    expect(screen.getByRole('link', { name: 'Build quote for FW-nq' })).toHaveAttribute('href', '/dashboard/orders/nq');
    expect(screen.getByRole('link', { name: 'Create revised quote for FW-rej' })).toHaveAttribute('href', '/dashboard/orders/rej');
  });

  it('old ?filter= links land on the matching tab', () => {
    renderList('/dashboard/orders?filter=pending_payment');
    expect(screen.getByTestId('tab-awaiting_payment')).toHaveAttribute('aria-selected', 'true');
    expect(numbers()).toEqual(['FW-acc']);
  });

  it('a tab click puts the tab in the URL', async () => {
    const user = userEvent.setup();
    renderList();
    await user.click(screen.getByTestId('tab-shipped'));
    expect(screen.getByTestId('where')).toHaveTextContent('/dashboard/orders?stage=shipped');
  });
});

describe('Orders & quotes: filters', () => {
  it('"Waiting on: Us" lists only requests waiting on us', async () => {
    const user = userEvent.setup();
    renderList();
    await user.click(screen.getByTestId('waiting-us'));
    expect(screen.getByTestId('waiting-us')).toHaveAttribute('aria-pressed', 'true');
    expect(numbers().sort()).toEqual(['FW-nq', 'FW-paid', 'FW-prod', 'FW-qc', 'FW-rej']);
    for (const r of bodyRows()) expect(within(r).getByTestId('waiting-on')).toHaveTextContent(/^Waiting on us$/);
    await user.click(screen.getByTestId('waiting-courier'));
    expect(numbers()).toEqual(['FW-ship']);
  });

  it('"Include not submitted" shows model_confirmed carts', async () => {
    const user = userEvent.setup();
    renderList();
    expect(screen.queryByText('FW-cart')).not.toBeInTheDocument();
    const toggle = screen.getByTestId('include-not-submitted');
    expect(toggle.closest('label')).toHaveTextContent('Include not submitted (1)');
    await user.click(toggle);
    const cart = screen.getByText('FW-cart').closest('tr')!;
    expect(within(cart).getByText('Awaiting checkout')).toBeInTheDocument();
    expect(within(cart).getByTestId('waiting-on')).toHaveTextContent('Waiting on customer');
    expect(count('open')).toBe('10');
  });

  it('search matches order no., customer, company and part', async () => {
    const user = userEvent.setup();
    renderList();
    const search = screen.getByPlaceholderText('Search by order no., customer, company or part...');
    await user.type(search, 'Wanda Works');
    expect(bodyRows()).toHaveLength(1);
    await user.clear(search);
    await user.type(search, 'w2.stl');
    expect(bodyRows()).toHaveLength(1);
    await user.clear(search);
    await user.type(search, 'FW-prod');
    expect(numbers()).toEqual(['FW-prod']);
  });
});

describe('Orders & quotes: one row per request', () => {
  it('a walk-in staff quote with no order is one row', async () => {
    const user = userEvent.setup();
    renderList('/dashboard/orders?stage=quote_sent');
    const walk = screen.getByText('QI-W1').closest('tr')!;
    expect(screen.queryByText('QI-W2')).not.toBeInTheDocument();
    expect(within(walk).getByText('Walk-in Wanda')).toBeInTheDocument();
    expect(within(walk).getByText('Wanda Works')).toBeInTheDocument();
    expect(within(walk).getByText('2')).toBeInTheDocument(); // parts
    expect(within(walk).getByText('₹500.00')).toBeInTheDocument();
    expect(within(walk).getByTestId('review-stage-quote_sent')).toBeInTheDocument();
    // The row opens the quote.
    await user.click(within(walk).getByText('Walk-in Wanda'));
    expect(screen.getByTestId('where')).toHaveTextContent('/dashboard/quote/w1');
  });

  it('an order with a staff quote is listed once, with the quote as its total', () => {
    q.workQueue = ok({ orders: [review('rq', 'quote_sent')], total: 1 });
    q.orders = ok([review('rq', 'quote_sent')]);
    q.needsQuote = ok([]);
    q.quotes = ok([
      // The customer's own price, then the two-part quote staff sent.
      line('own', { order: { id: 'rq', orderNumber: 'FW-rq', status: 'placed', reviewStage: 'quote_sent' }, status: 'accepted', sentAt: null, calculatedPrice: 999 }),
      line('s1', { order: { id: 'rq', orderNumber: 'FW-rq', status: 'placed', reviewStage: 'quote_sent' }, quoteGroupId: 'g', calculatedPrice: 184.46 }),
      line('s2', { order: { id: 'rq', orderNumber: 'FW-rq', status: 'placed', reviewStage: 'quote_sent' }, quoteGroupId: 'g', calculatedPrice: 306.17 }),
    ]);
    renderList();
    expect(bodyRows()).toHaveLength(1);
    expect(screen.getAllByText('FW-rq')).toHaveLength(1);
    const row = bodyRows()[0];
    expect(within(row).getByText('₹490.63')).toBeInTheDocument();
    // Parts follow the sent quote, like the total: 2 parts, not the order's 1.
    expect(row.querySelectorAll('td')[2]).toHaveTextContent(/^2$/);
    expect(within(row).getByTestId('review-stage-quote_sent')).toBeInTheDocument();
    expect(within(row).getByTestId('waiting-on')).toHaveTextContent('Waiting on customer');
  });

  it('parts with no price: "N need a quote", a total "so far", and "—" when none is priced', () => {
    q.workQueue = ok({ orders: [
      review('some', 'needs_quote', { totalAmount: 500, items: [{ id: 'a', totalPrice: 0 }, { id: 'b', totalPrice: 500 }] }),
      review('none', 'needs_quote', { items: [{ id: 'c', totalPrice: 0 }] }),
    ], total: 2 });
    q.quotes = ok([]);
    renderList('/dashboard/orders?stage=needs_quote');
    const some = screen.getByText('FW-some').closest('tr')!;
    expect(within(some).getByText('1 needs a quote')).toBeInTheDocument();
    expect(within(some).getByText('₹500.00')).toBeInTheDocument();
    expect(within(some).getByText('so far')).toBeInTheDocument();
    const none = screen.getByText('FW-none').closest('tr')!;
    expect(within(none).getByText('—', { selector: 'span' })).toBeInTheDocument();
  });

  it('sorts waiting on us first, then the longest in stage within each group', () => {
    const at = (d: number) => ({ updatedAt: daysAgo(d) });
    const orders = [
      order('us-1d', { status: 'in_production', ...at(1) }),
      review('cust-2d', 'quote_sent', at(2)),
      order('us-5d', { status: 'in_production', ...at(5) }),
      review('us-3d', 'needs_quote', { placedAt: daysAgo(3) }),
      review('cust-9d', 'quote_sent', at(9)),
      order('courier-4d', { status: 'shipped', ...at(4) }),
    ];
    q.workQueue = ok({ orders, total: orders.length });
    q.orders = ok([]);
    q.needsQuote = ok([]);
    q.quotes = ok([]);
    renderList();
    expect(numbers()).toEqual(['FW-us-5d', 'FW-us-3d', 'FW-us-1d', 'FW-cust-9d', 'FW-courier-4d', 'FW-cust-2d']);
  });

  it('a bank-transfer or Pay Later order awaiting payment waits on us (we record it)', () => {
    q.workQueue = ok({ orders: [
      order('bank', { status: 'placed', paymentMethod: 'bank_transfer', productionBlockedReason: 'no payment is recorded yet' }),
      order('acc', { status: 'quote_approved', reviewBeforePayment: true, productionBlockedReason: 'no payment yet' }),
    ], total: 2 });
    q.orders = ok([]);
    q.needsQuote = ok([]);
    q.quotes = ok([]);
    renderList('/dashboard/orders?stage=awaiting_payment');
    const bank = screen.getByText('FW-bank').closest('tr')!;
    expect(within(bank).getByTestId('waiting-on')).toHaveTextContent(/^Waiting on us$/);
    expect(within(bank).getByRole('link', { name: 'Record payment for FW-bank' })).toBeInTheDocument();
    const acc = screen.getByText('FW-acc').closest('tr')!;
    expect(within(acc).getByTestId('waiting-on')).toHaveTextContent(/^Waiting on customer$/);
    // Ours first.
    expect(numbers()).toEqual(['FW-bank', 'FW-acc']);
  });

  it("an unsent walk-in quote staff saved is under Needs a quote; a customer's own price draft is not", () => {
    const draft = (id: string, over: Record<string, unknown>) =>
      line(id, { status: 'draft', sentAt: null, calculatedPrice: 0, ...over });
    q.drafts = ok([
      ...walkIn,
      draft('xstaff01', { quoteGroupId: 'g' }),
      // A customer's own price calculation: no group of its own.
      draft('ycust001', { quoteGroupId: null, customer: null }),
      // From before quote groups: backfilled with quoteGroupId = id.
      draft('zlegacy1', { quoteGroupId: 'zlegacy1' }),
    ]);
    renderList('/dashboard/orders?stage=needs_quote');
    expect(count('needs_quote')).toBe('3');
    expect(numbers().sort()).toEqual(['FW-nq', 'FW-rej', 'QI-XSTAFF01']);
    const row = screen.getByText('QI-XSTAFF01').closest('tr')!;
    expect(within(row).getByTestId('stage-quote_not_sent')).toHaveTextContent('Quote not sent');
    expect(within(row).getByRole('link', { name: 'Send quote for QI-XSTAFF01' })).toHaveAttribute('href', '/dashboard/quote/xstaff01');
    expect(screen.queryByText('QI-YCUST001')).not.toBeInTheDocument();
    expect(screen.queryByText('QI-ZLEGACY1')).not.toBeInTheDocument();
    // The sent walk-in (also in the drafts response) is still one row.
    expect(count('quote_sent')).toBe('2');
  });
});

describe('Orders & quotes: states', () => {
  it('while loading, counts show "–", never 0, and rows are skeletons', () => {
    q.workQueue = loading();
    q.orders = loading();
    q.needsQuote = loading();
    q.awaiting = loading();
    q.quotes = loading();
    q.drafts = loading();
    renderList();
    for (const tab of ['open', 'needs_quote', 'quote_sent', 'awaiting_payment', 'ready_for_production', 'in_production', 'shipped', 'closed']) {
      expect(count(tab), tab).toBe('–');
    }
    expect(screen.getByTestId('include-not-submitted').closest('label')).toHaveTextContent('Include not submitted (–)');
    expect(screen.getByRole('status', { name: 'Loading orders and quotes' })).toBeInTheDocument();
    expect(screen.queryByText(/No requests/)).not.toBeInTheDocument();
  });

  it('one failed query: a banner names it, its counts show "?", the rest still count', async () => {
    const user = userEvent.setup();
    q.quotes = failed();
    renderList();
    const banner = screen.getByRole('alert');
    expect(banner).toHaveTextContent("Couldn't load staff quotes");
    expect(count('open')).toBe('?');
    expect(count('needs_quote')).toBe('?');
    expect(count('quote_sent')).toBe('?');
    expect(count('closed')).toBe('?');
    expect(count('awaiting_payment')).toBe('1');
    expect(count('in_production')).toBe('2');
    await user.click(within(banner).getByRole('button', { name: /try again/i }));
    expect(q.quotes.refetch).toHaveBeenCalled();
    expect(q.workQueue.refetch).not.toHaveBeenCalled();
  });

  it('empty tab: one sentence naming the tab', async () => {
    const user = userEvent.setup();
    q.workQueue = ok({ orders: [order('prod', { status: 'in_production' })], total: 1 });
    q.orders = ok([]);
    q.needsQuote = ok([]);
    q.quotes = ok([]);
    renderList();
    await user.click(screen.getByTestId('tab-shipped'));
    expect(screen.getByText('No requests in the Shipped tab right now.')).toBeInTheDocument();
  });

  it('first run: no orders or quotes ever', () => {
    q.workQueue = ok({ orders: [], total: 0 });
    q.orders = ok([]);
    q.needsQuote = ok([]);
    q.awaiting = ok([]);
    q.quotes = ok([]);
    q.drafts = ok([]);
    renderList();
    expect(screen.getByTestId('orders-first-run')).toHaveTextContent('No orders or quotes yet');
    expect(count('open')).toBe('0');
  });
});

describe('Orders & quotes: unsent staff quotes failing to load', () => {
  it('names them in the banner; Needs a quote and Open show "?"', () => {
    q.drafts = failed();
    renderList();
    expect(screen.getByRole('alert')).toHaveTextContent("Couldn't load unsent staff quotes");
    expect(count('needs_quote')).toBe('?');
    expect(count('open')).toBe('?');
    expect(count('shipped')).toBe('1');
  });
});

describe('Orders & quotes: cancelled quotes do not hide order parts or total', () => {
  it('falls back to order.items count and order.totalAmount when the only sent quote is cancelled', () => {
    const cancelledOrder = order('o-can', {
      status: 'placed',
      reviewBeforePayment: true,
      reviewStage: 'needs_quote',
      totalAmount: 5125.72,
      items: [
        { id: 'i1', fileName: 'PH011.stl', totalPrice: 500 },
        { id: 'i2', fileName: 'Bottom.stl', totalPrice: 1188.02 },
        { id: 'i3', fileName: 'Top.stl', totalPrice: 2621.91 },
      ],
    });
    q.workQueue = ok({ orders: [cancelledOrder], total: 1 });
    q.orders = ok([]);
    q.needsQuote = ok([cancelledOrder]);
    q.awaiting = ok([]);
    q.quotes = ok([
      line('c1', { order: { id: 'o-can', orderNumber: 'FW-o-can', status: 'placed', reviewStage: 'needs_quote' }, quoteGroupId: 'g-can', status: 'cancelled', sentAt: daysAgo(10), calculatedPrice: 1188.02 }),
      line('c2', { order: { id: 'o-can', orderNumber: 'FW-o-can', status: 'placed', reviewStage: 'needs_quote' }, quoteGroupId: 'g-can', status: 'cancelled', sentAt: daysAgo(10), calculatedPrice: 2621.91 }),
    ]);
    q.drafts = ok([]);

    renderList();
    const row = screen.getByText('FW-o-can').closest('tr')!;
    expect(within(row).getByText('3')).toBeInTheDocument();
    expect(within(row).getByText('₹5,125.72')).toBeInTheDocument();
  });
});
