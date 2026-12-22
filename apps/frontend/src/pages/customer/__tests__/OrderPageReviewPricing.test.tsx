import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, cleanup } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import OrderPage from '../OrderPage';
import axios from 'axios';

vi.mock('axios');
vi.mock('@/lib/api', () => ({
  getAuthHeaders: () => ({ Authorization: 'Bearer mock-token' }),
  extractErrorMessage: (err: any) => err?.message || 'Error loading order',
}));

vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));
vi.mock('@/lib/razorpay', () => ({
  openRazorpayCheckout: vi.fn(),
  pollForOrderPaid: vi.fn(),
  processPaymentRetry: vi.fn(),
}));

const baseOrder = (items: any[]) => ({
  id: 'ord-rev-1',
  orderNumber: 'FW-REV-1',
  status: 'placed',
  reviewBeforePayment: true,
  reviewStage: 'needs_quote',
  subtotal: 500,
  deliveryCost: 40,
  taxAmount: 90,
  totalAmount: 630,
  placedAt: new Date().toISOString(),
  customer: { name: 'Jane', email: 'jane@example.com', phone: '9876543210' },
  items,
});

function renderOrder() {
  return render(
    <MemoryRouter initialEntries={['/order/ord-rev-1']}>
      <Routes>
        <Route path="/order/:id" element={<OrderPage />} />
      </Routes>
    </MemoryRouter>
  );
}

describe('OrderPage — unpriced review parts note under Total (#645)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it('notes excluded unpriced review parts under Total', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: baseOrder([
        { id: 'i1', fileName: 'ok.stl', quantity: 1, totalPrice: 500 },
        { id: 'i2', fileName: 'bad.stl', quantity: 1, totalPrice: 0, reviewReason: 'DFM block (score 12)' },
      ]),
    });

    renderOrder();
    expect(await screen.findByTestId('total-excludes-unpriced-note')).toHaveTextContent(
      'Excludes 1 part awaiting our quote.'
    );
  });

  it('omits the note when all parts are priced or cannot be printed', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: baseOrder([
        { id: 'i1', fileName: 'ok.stl', quantity: 1, totalPrice: 500 },
        { id: 'i2', fileName: 'nope.stl', quantity: 1, totalPrice: 0, cannotPrint: true },
      ]),
    });

    renderOrder();
    await screen.findByText('ok.stl');
    expect(screen.queryByTestId('total-excludes-unpriced-note')).not.toBeInTheDocument();
  });
});

