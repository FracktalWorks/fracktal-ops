import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import OrderPage from '../OrderPage';
import axios from 'axios';
import * as razorpayLib from '@/lib/razorpay';

vi.mock('axios');
vi.mock('@/lib/api', () => ({
  getAuthHeaders: () => ({ Authorization: 'Bearer mock-token' }),
  extractErrorMessage: (err: any) => err?.message || 'Error loading order',
}));

// Mock components that require WebGL/browser canvas
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));

describe('OrderPage — Retry Payment Flow', () => {
  const orderId = 'order-retry-unit-1';

  const mockOrderData = (status: string) => ({
    id: orderId,
    orderNumber: 'FW-ORD-001',
    status,
    subtotal: 1200,
    deliveryCost: 50,
    taxAmount: 250,
    totalAmount: 1500,
    totalAmountPaise: 150000,
    placedAt: new Date().toISOString(),

    customer: {
      name: 'John Doe',
      email: 'john@example.com',
      phone: '9876543210',
      address: '123 Main St',
      city: 'Bengaluru',
      state: 'Karnataka',
      pincode: '560001',
    },
    items: [
      {
        id: 'item-1',
        fileName: 'part.stl',
        quantity: 1,
        unitPrice: 1500,
        totalPrice: 1500,
      },
    ],
  });

  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  function renderOrderPage() {
    return render(
      <MemoryRouter initialEntries={[`/order/${orderId}`]}>
        <Routes>
          <Route path="/order/:id" element={<OrderPage />} />
        </Routes>
      </MemoryRouter>
    );
  }

  it('while online payment is paused, says our team will send payment details and offers no Retry Payment', async () => {
    (globalThis as any).__onlinePayments = false;
    try {
      vi.mocked(axios.get).mockResolvedValueOnce({ data: mockOrderData('pending_payment') });
      renderOrderPage();
      await waitFor(() => expect(screen.getByText('Next: payment')).toBeInTheDocument());
      expect(screen.queryByRole('button', { name: /retry payment/i })).not.toBeInTheDocument();
      expect(screen.getAllByText(/Our team will send you payment details/).length).toBeGreaterThan(0);
    } finally {
      delete (globalThis as any).__onlinePayments;
    }
  });

  it('renders Retry Payment button when order status is pending_payment', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: mockOrderData('pending_payment') });

    renderOrderPage();

    await waitFor(() => {
      expect(screen.getByText('Complete your payment')).toBeInTheDocument();
    });

    const retryBtn = screen.getByRole('button', { name: /retry payment/i });
    expect(retryBtn).toBeInTheDocument();
    expect(retryBtn).not.toBeDisabled();
  });

  it('does NOT render Retry Payment button when order status is paid', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: mockOrderData('paid') });

    renderOrderPage();

    await waitFor(() => {
      expect(screen.getByText('FW-ORD-001')).toBeInTheDocument();
    });

    expect(screen.queryByText('Complete your payment')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /retry payment/i })).not.toBeInTheDocument();
  });

  it('does NOT render Retry Payment button when order is cancelled or refunded', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: mockOrderData('cancelled') });

    renderOrderPage();

    await waitFor(() => {
      expect(screen.getByText(/This order was cancelled/i)).toBeInTheDocument();
    });

    expect(screen.queryByRole('button', { name: /retry payment/i })).not.toBeInTheDocument();
  });

  it('clicking Retry Payment invokes processPaymentRetry and disables button while in progress', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: mockOrderData('pending_payment') });

    let resolveRetry!: (val: boolean) => void;
    const retryPromise = new Promise<boolean>((resolve) => {
      resolveRetry = resolve;
    });

    const retrySpy = vi.spyOn(razorpayLib, 'processPaymentRetry').mockReturnValueOnce(retryPromise);

    renderOrderPage();

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /retry payment/i })).toBeInTheDocument();
    });

    const retryBtn = screen.getByRole('button', { name: /retry payment/i });
    fireEvent.click(retryBtn);

    expect(retrySpy).toHaveBeenCalledWith(
      orderId,
      expect.stringContaining('/api'),
      expect.objectContaining({ name: 'John Doe', email: 'john@example.com' }),
      expect.any(Function),
    );

    // Button should now be disabled and show loading state
    expect(screen.getByRole('button', { name: /processing/i })).toBeDisabled();
    expect(screen.getByText(/processing/i)).toBeInTheDocument();


    // Finish retry as success and mock subsequent order refresh returning paid
    vi.mocked(axios.get).mockResolvedValueOnce({ data: mockOrderData('paid') });
    resolveRetry(true);

    await waitFor(() => {
      expect(screen.queryByRole('button', { name: /retry payment/i })).not.toBeInTheDocument();
    });
  });

  it('leaves Retry Payment available if customer cancels payment', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: mockOrderData('pending_payment') });
    vi.spyOn(razorpayLib, 'processPaymentRetry').mockResolvedValueOnce(false);
    // Subsequent refresh still returns pending_payment
    vi.mocked(axios.get).mockResolvedValueOnce({ data: mockOrderData('pending_payment') });

    renderOrderPage();

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /retry payment/i })).toBeInTheDocument();
    });

    const retryBtn = screen.getByRole('button', { name: /retry payment/i });
    fireEvent.click(retryBtn);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /retry payment/i })).not.toBeDisabled();
    });
  });
});
