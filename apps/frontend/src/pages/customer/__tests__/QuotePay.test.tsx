import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const { mockPost, openRazorpay, pollPaid } = vi.hoisted(() => ({
  mockPost: vi.fn(), openRazorpay: vi.fn(), pollPaid: vi.fn(),
}));
// create(): the real @/lib/api builds its clients at import.
vi.mock('axios', () => ({ default: { post: mockPost, get: vi.fn(), create: () => ({ interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } } }) } }));
vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/api')>()), getAuthHeaders: () => ({ Authorization: 'Bearer t' }) }));
vi.mock('@/lib/razorpay', () => ({ openRazorpayCheckout: openRazorpay, pollForOrderPaid: pollPaid }));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));

import QuoteDetailPage from '../QuoteDetailPage';

function group(orderStatus: string) {
  return {
    id: 'g1', status: 'accepted', subtotal: 1000, taxAmount: 180, shippingPrice: 0, createdAt: '2026-10-16T00:00:00Z',
    items: [{ id: 'q1', status: 'accepted', quantity: 1, calculatedPrice: 1000, taxAmount: 180, shippingPrice: 0,
              fileName: 'bracket.stl', createdAt: '2026-10-16T00:00:00Z',
              order: { id: 'o1', orderNumber: 'FW-1', status: orderStatus } }],
  };
}

function renderWith(orderStatus: string) {
  window.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => group(orderStatus) })) as any;
  render(
    <MemoryRouter initialEntries={['/quotes/g1']}>
      <Routes><Route path="/quotes/:id" element={<QuoteDetailPage />} /></Routes>
    </MemoryRouter>,
  );
}

describe('paying an accepted quote (2026-10-16 flow review)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockPost.mockResolvedValue({ data: { intentId: 'i1' } });
    openRazorpay.mockResolvedValue(undefined);
    pollPaid.mockResolvedValue(true);
  });

  it('a just-accepted quote can be paid, through the /api payment route', async () => {
    renderWith('quote_approved');
    fireEvent.click(await screen.findByRole('button', { name: /pay ₹/i }));
    await waitFor(() => expect(mockPost).toHaveBeenCalled());
    expect(mockPost.mock.calls[0][0]).toMatch(/\/api\/orders\/o1\/payment-intent$/);
    expect(pollPaid.mock.calls[0][1]).toMatch(/\/api$/);
  });

  it('a paid order says the payment was received', async () => {
    renderWith('paid');
    expect(await screen.findByText('Payment received')).toBeInTheDocument();
    expect(screen.getByText(/is paid/i)).toBeInTheDocument();
  });

  it('once in production, it never asks to pay again and does not claim it was paid', async () => {
    renderWith('in_production');
    // Staff may start an unpaid order (#479 override), so only "confirmed" is safe to say.
    expect(await screen.findByText(/is confirmed/i)).toBeInTheDocument();
    expect(screen.queryByText(/is paid/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /pay ₹/i })).not.toBeInTheDocument();
  });
});
