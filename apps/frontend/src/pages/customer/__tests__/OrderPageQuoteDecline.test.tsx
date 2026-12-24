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

vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));
vi.mock('@/lib/razorpay', () => ({
  openRazorpayCheckout: vi.fn(),
  pollForOrderPaid: vi.fn(),
  processPaymentRetry: vi.fn(),
}));

describe('OrderPage — Quote Decline / Reject Flow', () => {
  const orderId = 'order-decline-test-1';

  const mockOrderData = (overrides = {}) => ({
    id: orderId,
    orderNumber: 'FW-DEC-001',
    status: 'placed',
    reviewStage: 'quote_sent',
    subtotal: 12000,
    deliveryCost: 500,
    taxAmount: 2500,
    totalAmount: 15000,
    placedAt: new Date().toISOString(),
    customer: {
      name: 'Jane Doe',
      email: 'jane@example.com',
      phone: '9999999999',
    },
    items: [
      {
        id: 'item-1',
        fileName: 'complex_part.stl',
        quantity: 1,
        totalPrice: 15000,
      },
    ],
    ...overrides,
  });

  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('renders Decline quote button next to Accept quote and pay when reviewStage is quote_sent', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: mockOrderData() });

    render(
      <MemoryRouter initialEntries={[`/order/${orderId}`]}>
        <Routes>
          <Route path="/order/:id" element={<OrderPage />} />
        </Routes>
      </MemoryRouter>,
    );

    expect(await screen.findByRole('button', { name: /accept quote and pay/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /decline quote/i })).toBeInTheDocument();
  });

  it('opens decline dialog, validates reason requirement, and posts to /reject-quote', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: mockOrderData() });

    const fetchSpy = vi.fn(async (_url: string, _init?: RequestInit) => ({
      ok: true,
      status: 200,
      json: async () => ({ success: true, reviewStage: 'quote_rejected' }),
    }));
    window.fetch = fetchSpy as unknown as typeof window.fetch;

    render(
      <MemoryRouter initialEntries={[`/order/${orderId}`]}>
        <Routes>
          <Route path="/order/:id" element={<OrderPage />} />
        </Routes>
      </MemoryRouter>,
    );

    const declineBtn = await screen.findByRole('button', { name: /decline quote/i });
    fireEvent.click(declineBtn);

    // Dialog title
    expect(await screen.findByRole('heading', { name: 'Decline this quote?' })).toBeInTheDocument();

    // Confirm button inside modal
    const confirmButtons = screen.getAllByRole('button', { name: /decline quote/i });
    const modalConfirmBtn = confirmButtons[confirmButtons.length - 1];
    expect(modalConfirmBtn).toBeDisabled(); // No reason selected yet

    // Select "Other" -> needs text
    fireEvent.click(screen.getByLabelText('Other'));
    expect(modalConfirmBtn).toBeDisabled();

    // Provide text for "Other"
    fireEvent.change(screen.getByLabelText('Details'), { target: { value: 'Budget exceeded for this prototype' } });
    expect(modalConfirmBtn).not.toBeDisabled();

    // Click confirm
    fireEvent.click(modalConfirmBtn);

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining(`/api/customers/orders/${orderId}/reject-quote`),
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({
            reasonCode: 'other',
            reason: 'Budget exceeded for this prototype',
          }),
        }),
      );
    });
  });

  it('renders Quote declined banner when reviewStage is quote_rejected', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({
        reviewStage: 'quote_rejected',
        quoteRejection: {
          reasonLabel: 'Price too high',
          reason: 'Too expensive for our budget',
          by: 'customer',
        },
      }),
    });

    render(
      <MemoryRouter initialEntries={[`/order/${orderId}`]}>
        <Routes>
          <Route path="/order/:id" element={<OrderPage />} />
        </Routes>
      </MemoryRouter>,
    );

    expect((await screen.findAllByText('Quote declined')).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Price too high/)).toBeInTheDocument();
    expect(screen.getByText(/Too expensive for our budget/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /accept quote and pay/i })).not.toBeInTheDocument();
  });

  it('preserves quote details and Decline quote option when checkout is dismissed from Accept quote and pay', async () => {
    // 1. Initial load: quote_sent
    vi.mocked(axios.get).mockResolvedValueOnce({ data: mockOrderData() });
    // 2. Refresh after approve-quote: quote_approved
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({
        status: 'quote_approved',
        reviewStage: null,
        quoteBacked: true,
        canDeclineQuote: true,
        hasSucceededPayment: false,
      }),
    });
    // 3. Refresh after dismissing Razorpay modal: pending_payment (still quote-backed & declineable)
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({
        status: 'pending_payment',
        reviewStage: null,
        quoteBacked: true,
        canDeclineQuote: true,
        hasSucceededPayment: false,
      }),
    });
    // 4. Refresh after declining quote: placed + quote_rejected
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({
        status: 'placed',
        reviewStage: 'quote_rejected',
        quoteBacked: true,
        canDeclineQuote: false,
        quoteRejection: { reasonLabel: 'Price too high', by: 'customer' },
      }),
    });

    vi.spyOn(razorpayLib, 'processPaymentRetry').mockResolvedValueOnce(false);
    const fetchSpy = vi.fn(async (url: string) => {
      if (url.includes('/approve-quote')) {
        return { ok: true, status: 200, json: async () => ({ success: true, status: 'quote_approved' }) };
      }
      return {
        ok: true,
        status: 200,
        json: async () => ({ success: true, reviewStage: 'quote_rejected', status: 'placed' }),
      };
    });
    window.fetch = fetchSpy as unknown as typeof window.fetch;

    render(
      <MemoryRouter initialEntries={[`/order/${orderId}`]}>
        <Routes>
          <Route path="/order/:id" element={<OrderPage />} />
        </Routes>
      </MemoryRouter>,
    );

    fireEvent.click(await screen.findByRole('button', { name: /accept quote and pay/i }));

    // After closing checkout, page lands in pending_payment WITHOUT losing quote details or Decline quote
    expect(await screen.findByText('Custom Quote Details')).toBeInTheDocument();
    expect(screen.getByText('Complete your payment')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /retry payment/i })).toBeInTheDocument();
    const declineBtn = screen.getByRole('button', { name: /decline quote/i });
    expect(declineBtn).toBeInTheDocument();

    // Customer can now decline the quote from pending_payment
    fireEvent.click(declineBtn);
    fireEvent.click(await screen.findByLabelText('Price too high'));
    const modalConfirmBtn = screen.getAllByRole('button', { name: /decline quote/i }).at(-1)!;
    fireEvent.click(modalConfirmBtn);

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining(`/api/customers/orders/${orderId}/reject-quote`),
        expect.objectContaining({ method: 'POST' }),
      );
    });
    expect(await screen.findByRole('heading', { level: 1, name: 'Quote declined' })).toBeInTheDocument();
  });

  it('derives quote provenance from sent quoteLineItems even when quoteBacked flag is omitted', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({
        status: 'pending_payment',
        reviewStage: null,
        reviewBeforePayment: true,
        quoteLineItems: [{ id: 'ql-1', status: 'accepted', sentAt: '2026-11-01T00:00:00Z' }],
      }),
    });

    render(
      <MemoryRouter initialEntries={[`/order/${orderId}`]}>
        <Routes>
          <Route path="/order/:id" element={<OrderPage />} />
        </Routes>
      </MemoryRouter>,
    );

    expect(await screen.findByText('Custom Quote Details')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /decline quote/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /retry payment/i })).toBeInTheDocument();
  });

  it('does NOT expose quote details or Decline quote for ordinary non-quote pending_payment orders', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({
        status: 'pending_payment',
        reviewStage: null,
        reviewBeforePayment: false,
        quoteBacked: false,
        canDeclineQuote: false,
        quoteLineItems: [{ id: 'ql-self', status: 'accepted', sentAt: null }],
      }),
    });

    render(
      <MemoryRouter initialEntries={[`/order/${orderId}`]}>
        <Routes>
          <Route path="/order/:id" element={<OrderPage />} />
        </Routes>
      </MemoryRouter>,
    );

    expect(await screen.findByText('Complete your payment')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /retry payment/i })).toBeInTheDocument();
    expect(screen.queryByText('Custom Quote Details')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /decline quote/i })).not.toBeInTheDocument();
  });
});

