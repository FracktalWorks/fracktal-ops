import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, cleanup } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import axios from 'axios';
import OrderPage from '../OrderPage';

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

  it.each(['cancelled', 'refunded'])(
    'does not promise production for %s orders',
    async (status) => {
      vi.mocked(axios.get).mockResolvedValueOnce({ data: makeOrder({ status }) });
      renderOrderPage();

      await waitFor(() => expect(screen.getByTestId('whats-next-message')).toBeInTheDocument());
      const msg = screen.getByTestId('whats-next-message').textContent || '';
      expect(msg).not.toMatch(/begin production/i);
      expect(msg).toContain(`This order has been ${status}`);
    },
  );

  it('explains revised quote review when reviewStage is quote_rejected', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: makeOrder({ status: 'placed', reviewBeforePayment: true, reviewStage: 'quote_rejected' }),
    });
    renderOrderPage();

    await waitFor(() => expect(screen.getByTestId('whats-next-message')).toBeInTheDocument());
    const msg = screen.getByTestId('whats-next-message').textContent || '';
    expect(msg).not.toMatch(/begin production/i);
    expect(msg).toMatch(/revised quote/i);
  });

  it('explains quote review and approval before production for needs_quote orders', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: makeOrder({ status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote' }),
    });
    renderOrderPage();

    await waitFor(() => expect(screen.getByTestId('whats-next-message')).toBeInTheDocument());
    const msg = screen.getByTestId('whats-next-message').textContent || '';
    expect(msg).not.toMatch(/review your order and begin production/i);
    expect(msg).toMatch(/preparing a custom quote/i);
  });

  it('explains quote acceptance and payment for quote_sent orders', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: makeOrder({ status: 'placed', reviewBeforePayment: true, reviewStage: 'quote_sent' }),
    });
    renderOrderPage();

    await waitFor(() => expect(screen.getByTestId('whats-next-message')).toBeInTheDocument());
    const msg = screen.getByTestId('whats-next-message').textContent || '';
    expect(msg).toMatch(/custom quote is ready/i);
    expect(msg).toMatch(/after payment is confirmed/i);
  });

  it('keeps standard production message for paid/confirmed orders', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: makeOrder({ status: 'paid' }),
    });
    renderOrderPage();

    await waitFor(() => expect(screen.getByTestId('whats-next-message')).toBeInTheDocument());
    const msg = screen.getByTestId('whats-next-message').textContent || '';
    expect(msg).toMatch(/review your order and begin production/i);
  });
});
