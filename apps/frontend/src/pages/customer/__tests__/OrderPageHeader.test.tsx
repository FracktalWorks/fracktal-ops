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

  // The header shows the shared status copy (lib/orderStatusCopy, unit-tested
  // over every status); these check the page uses it.
  it.each([
    [{ status: 'cancelled', reviewStage: 'quote_sent' }, 'Order Cancelled'],
    [{ status: 'refunded' }, 'Order Refunded'],
    [{ status: 'placed', reviewStage: 'quote_rejected' }, 'Quote declined'],
    [{ status: 'placed', reviewStage: 'quote_sent' }, 'Your Quote Is Ready'],
    [{ status: 'placed', reviewStage: 'needs_quote' }, 'Order Under Review'],
    [{ status: 'pending_payment' }, 'Awaiting payment'],
    [{ status: 'in_production' }, 'In Production'],
    [{ status: 'shipped' }, 'Order Shipped'],
    [{ status: 'delivered' }, 'Order Delivered'],
  ])('%o shows "%s", not Order Placed Successfully', async (overrides, title) => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: makeOrder(overrides) });
    renderOrderPage();

    await waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(title));
    expect(screen.queryByText(/Order Placed Successfully!/i)).not.toBeInTheDocument();
    expect(screen.getByText('FW-476')).toBeInTheDocument();
  });

  it('a placed order without review still says Order Placed Successfully!', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: makeOrder({ status: 'placed' }) });
    renderOrderPage();

    await waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Order Placed Successfully!'));
  });
});
