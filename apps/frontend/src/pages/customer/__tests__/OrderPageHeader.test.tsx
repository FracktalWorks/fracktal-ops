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
  id: 'order-476',
  orderNumber: 'FW-476',
  projectName: 'Drone Frame Rev 2',
  status: 'placed',
  deliveryMethod: 'standard',
  subtotal: 1000,
  deliveryCost: 50,
  taxAmount: 180,
  totalAmount: 1230,
  placedAt: new Date().toISOString(),
  items: [{ id: 'item-1', fileName: 'frame.stl', quantity: 1, unitPrice: 1000, totalPrice: 1000 }],
  ...overrides,
});

function renderOrderPage() {
  return render(
    <MemoryRouter initialEntries={['/order/order-476']}>
      <Routes>
        <Route path="/order/:id" element={<OrderPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('OrderPage state-driven header (#476)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it('shows Order Cancelled and never Order Placed Successfully for cancelled orders', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: makeOrder({ status: 'cancelled', reviewStage: 'quote_sent' }),
    });
    renderOrderPage();

    await waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Order Cancelled'));
    expect(screen.queryByText(/Order Placed Successfully!/i)).not.toBeInTheDocument();
    expect(screen.getByText('FW-476')).toBeInTheDocument();
    expect(screen.getByText(/Project: Drone Frame Rev 2/)).toBeInTheDocument();
  });

  it('shows Order Refunded and never Order Placed Successfully for refunded orders', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: makeOrder({ status: 'refunded' }),
    });
    renderOrderPage();

    await waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Order Refunded'));
    expect(screen.queryByText(/Order Placed Successfully!/i)).not.toBeInTheDocument();
    expect(screen.getByText('FW-476')).toBeInTheDocument();
  });

  it('shows Quote Declined and never Order Placed Successfully when reviewStage is quote_rejected', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: makeOrder({ status: 'placed', reviewBeforePayment: true, reviewStage: 'quote_rejected' }),
    });
    renderOrderPage();

    await waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Quote Declined'));
    expect(screen.queryByText(/Order Placed Successfully!/i)).not.toBeInTheDocument();
    expect(screen.getByText('FW-476')).toBeInTheDocument();
  });

  it('shows Custom Quote Ready when reviewStage is quote_sent', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: makeOrder({ status: 'placed', reviewBeforePayment: true, reviewStage: 'quote_sent' }),
    });
    renderOrderPage();

    await waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Custom Quote Ready'));
    expect(screen.queryByText(/Order Placed Successfully!/i)).not.toBeInTheDocument();
  });

  it('shows Order Under Review when reviewStage is needs_quote', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: makeOrder({ status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote' }),
    });
    renderOrderPage();

    await waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Order Under Review'));
    expect(screen.queryByText(/Order Placed Successfully!/i)).not.toBeInTheDocument();
  });

  it('shows Order Placed Successfully! for active confirmed/paid orders', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: makeOrder({ status: 'confirmed' }),
    });
    renderOrderPage();

    await waitFor(() =>
      expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Order Placed Successfully!'),
    );
    expect(screen.getByText('FW-476')).toBeInTheDocument();
  });
});
