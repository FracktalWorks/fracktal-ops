import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, cleanup } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import axios from 'axios';
import OrderPage from '../OrderPage';
import { getOrderStatusCopy } from '@/lib/orderStatusCopy';

vi.mock('axios', () => {
  const client = {
    get: vi.fn(),
    post: vi.fn(),
    interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    defaults: { timeout: 200000 },
  };
  return {
    default: {
      ...client,
      create: vi.fn(() => client),
    },
  };
});

vi.mock('@/hooks/use-toast', () => ({ toast: vi.fn() }));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));

const makeOrder = (overrides: Record<string, any> = {}) => ({
  id: 'order-485',
  orderNumber: 'FW-485',
  status: 'placed',
  deliveryMethod: 'standard',
  subtotal: 1000,
  deliveryCost: 50,
  taxAmount: 180,
  totalAmount: 1230,
  placedAt: new Date().toISOString(),
  items: [{ id: 'item-1', fileName: 'part.stl', quantity: 1, unitPrice: 1000, totalPrice: 1000 }],
  ...overrides,
});

function renderOrderPage() {
  return render(
    <MemoryRouter initialEntries={['/order/order-485']}>
      <Routes>
        <Route path="/order/:id" element={<OrderPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("OrderPage What's Next banner (#485)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it.each([
    { status: 'cancelled' },
    { status: 'refunded' },
    { status: 'placed', reviewStage: 'quote_rejected' },
    { status: 'placed', reviewStage: 'needs_quote' },
    { status: 'placed', reviewStage: 'quote_sent' },
    { status: 'pending_payment' },
    { status: 'paid' },
    { status: 'shipped' },
    { status: 'delivered' },
  ])('%o shows its own next step', async (overrides) => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: makeOrder(overrides) });
    renderOrderPage();

    const message = await screen.findByTestId('whats-next-message');
    expect(message).toHaveTextContent(getOrderStatusCopy(overrides).nextStep);
  });

  it('a cancelled order is not promised production', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: makeOrder({ status: 'cancelled' }) });
    renderOrderPage();

    const message = await screen.findByTestId('whats-next-message');
    expect(message.textContent).not.toMatch(/production/i);
  });

  it('a sent quote points at the Accept button on this page', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: makeOrder({ status: 'placed', reviewStage: 'quote_sent' }) });
    renderOrderPage();

    const message = await screen.findByTestId('whats-next-message');
    expect(message).toHaveTextContent('Accept quote and pay');
    expect(screen.getByRole('button', { name: /Accept quote and pay/i })).toBeInTheDocument();
    expect(screen.queryByTestId('whats-next-action')).not.toBeInTheDocument();
  });

  it('other orders show no extra link', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: makeOrder({ status: 'paid' }) });
    renderOrderPage();

    await screen.findByTestId('whats-next-message');
    expect(screen.queryByTestId('whats-next-action')).not.toBeInTheDocument();
  });
});
