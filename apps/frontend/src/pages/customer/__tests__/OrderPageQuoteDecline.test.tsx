import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react';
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

  it('renders Decline Quote button next to Accept Quote & Pay when reviewStage is quote_sent', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: mockOrderData() });

    render(
      <MemoryRouter initialEntries={[`/order/${orderId}`]}>
        <Routes>
          <Route path="/order/:id" element={<OrderPage />} />
        </Routes>
      </MemoryRouter>,
    );

    expect(await screen.findByRole('button', { name: /accept quote & pay/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /decline quote/i })).toBeInTheDocument();
  });

  it('opens decline dialog, validates reason requirement, and posts to /reject-quote', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: mockOrderData() });

    const fetchSpy = vi.fn(async (_url: string, _init?: RequestInit) => ({
      ok: true,
      status: 200,
      json: async () => ({ success: true, reviewStage: 'quote_rejected' }),
    }));
    window.fetch = fetchSpy as any;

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
    expect(await screen.findByRole('heading', { name: 'Decline Quote' })).toBeInTheDocument();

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

  it('renders Quote Declined banner when reviewStage is quote_rejected', async () => {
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

    expect((await screen.findAllByText('Quote Declined')).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Price too high/)).toBeInTheDocument();
    expect(screen.getByText(/Too expensive for our budget/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /accept quote & pay/i })).not.toBeInTheDocument();
  });
});

