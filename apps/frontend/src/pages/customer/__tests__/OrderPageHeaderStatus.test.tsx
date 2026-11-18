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

describe('OrderPage — Dynamic Header Status', () => {
  const orderId = 'order-header-status-test-1';

  const mockOrderData = (overrides = {}) => ({
    id: orderId,
    orderNumber: 'FW-HDR-001',
    status: 'placed',
    reviewStage: null,
    subtotal: 1200,
    deliveryCost: 50,
    taxAmount: 250,
    totalAmount: 1500,
    placedAt: new Date().toISOString(),
    customer: {
      name: 'Test Customer',
      email: 'test@example.com',
      phone: '9876543210',
    },
    items: [
      {
        id: 'item-1',
        fileName: 'part1.stl',
        quantity: 1,
        totalPrice: 1500,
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

  function renderPage() {
    return render(
      <MemoryRouter initialEntries={[`/order/${orderId}`]}>
        <Routes>
          <Route path="/order/:id" element={<OrderPage />} />
        </Routes>
      </MemoryRouter>
    );
  }

  it('renders "Order Cancelled" header and never says "Order Placed Successfully" on cancelled order', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({
        status: 'cancelled',
        notes: 'CAD model has 0.3mm walls below 0.8mm minimum tolerance',
      }),
    });

    renderPage();

    expect(await screen.findByRole('heading', { level: 1, name: 'Order Cancelled' })).toBeInTheDocument();
    expect(screen.getByText('This order has been cancelled and will not proceed to manufacturing.')).toBeInTheDocument();
    expect(screen.queryByText('Order Placed Successfully!')).not.toBeInTheDocument();
    expect(screen.getByText(/CAD model has 0.3mm walls/)).toBeInTheDocument();
  });

  it('renders "Order Refunded" header on refunded order', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({ status: 'refunded' }),
    });

    renderPage();

    expect(await screen.findByRole('heading', { level: 1, name: 'Order Refunded' })).toBeInTheDocument();
    expect(screen.getByText('This order has been cancelled and any payments have been refunded.')).toBeInTheDocument();
    expect(screen.queryByText('Order Placed Successfully!')).not.toBeInTheDocument();
  });

  it('renders "Quote Declined" header when reviewStage is quote_rejected', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({
        status: 'placed',
        reviewStage: 'quote_rejected',
        quoteRejection: { reasonLabel: 'Price too high' },
      }),
    });

    renderPage();

    expect(await screen.findByRole('heading', { level: 1, name: 'Quote Declined' })).toBeInTheDocument();
    expect(screen.getByText('You declined this quote. Our engineering team has been notified.')).toBeInTheDocument();
    expect(screen.queryByText('Order Placed Successfully!')).not.toBeInTheDocument();
  });

  it('renders "Custom Quote Ready" header when reviewStage is quote_sent', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({
        status: 'placed',
        reviewStage: 'quote_sent',
      }),
    });

    renderPage();

    expect(await screen.findByRole('heading', { level: 1, name: 'Custom Quote Ready' })).toBeInTheDocument();
    expect(screen.getByText('Our engineering team has reviewed your 3D models and prepared a custom quote.')).toBeInTheDocument();
    expect(screen.queryByText('Order Placed Successfully!')).not.toBeInTheDocument();
  });

  it('renders "Order Under Review" header when reviewStage is needs_quote', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({
        status: 'placed',
        reviewStage: 'needs_quote',
      }),
    });

    renderPage();

    expect(await screen.findByRole('heading', { level: 1, name: 'Order Under Review' })).toBeInTheDocument();
    expect(screen.getByText('Our engineering team is currently reviewing your 3D models and preparing custom pricing.')).toBeInTheDocument();
    expect(screen.queryByText('Order Placed Successfully!')).not.toBeInTheDocument();
  });

  it('renders "Order Placed Successfully!" for confirmed active orders', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({
        status: 'placed',
        reviewStage: null,
      }),
    });

    renderPage();

    expect(await screen.findByRole('heading', { level: 1, name: 'Order Placed Successfully!' })).toBeInTheDocument();
    expect(screen.getByText("Thank you for your order. We'll send you updates via email.")).toBeInTheDocument();
  });
});

