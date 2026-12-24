import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, cleanup } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import OrderPage from '../OrderPage';
import { getOrderStatusCopy } from '@/lib/orderStatusCopy';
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

  it('renders "Order cancelled" header and never says "Order Placed Successfully" on cancelled order', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({
        status: 'cancelled',
        notes: '3D model has 0.3mm walls below 0.8mm minimum tolerance',
      }),
    });

    renderPage();

    expect(await screen.findByRole('heading', { level: 1, name: 'Order cancelled' })).toBeInTheDocument();
    expect(screen.getByText(getOrderStatusCopy({ status: 'cancelled' }).subtitle)).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1 })).not.toHaveTextContent('Order placed');
    expect(screen.getByText(/3D model has 0.3mm walls/)).toBeInTheDocument();
  });

  it('renders "Order refunded" header on refunded order', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({ status: 'refunded' }),
    });

    renderPage();

    expect(await screen.findByRole('heading', { level: 1, name: 'Order refunded' })).toBeInTheDocument();
    expect(screen.getByText(getOrderStatusCopy({ status: 'refunded' }).subtitle)).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1 })).not.toHaveTextContent('Order placed');
  });

  it('renders "Quote declined" header when reviewStage is quote_rejected', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({
        status: 'placed',
        reviewStage: 'quote_rejected',
        quoteRejection: { reasonLabel: 'Price too high' },
      }),
    });

    renderPage();

    expect(await screen.findByRole('heading', { level: 1, name: 'Quote declined' })).toBeInTheDocument();
    expect(screen.getByText(getOrderStatusCopy({ status: 'placed', reviewStage: 'quote_rejected' }).subtitle)).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1 })).not.toHaveTextContent('Order placed');
  });

  it('renders "Your quote is ready" header when reviewStage is quote_sent', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({
        status: 'placed',
        reviewStage: 'quote_sent',
      }),
    });

    renderPage();

    expect(await screen.findByRole('heading', { level: 1, name: 'Your quote is ready' })).toBeInTheDocument();
    expect(screen.getByText(getOrderStatusCopy({ status: 'placed', reviewStage: 'quote_sent' }).subtitle)).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1 })).not.toHaveTextContent('Order placed');
  });

  it('renders "Order under review" header when reviewStage is needs_quote', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({
        status: 'placed',
        reviewStage: 'needs_quote',
      }),
    });

    renderPage();

    expect(await screen.findByRole('heading', { level: 1, name: 'Order under review' })).toBeInTheDocument();
    expect(screen.getByText(getOrderStatusCopy({ status: 'placed', reviewStage: 'needs_quote' }).subtitle)).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1 })).not.toHaveTextContent('Order placed');
  });

  it('renders "Order placed" for confirmed active orders', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: mockOrderData({
        status: 'placed',
        reviewStage: null,
      }),
    });

    renderPage();

    expect(await screen.findByRole('heading', { level: 1, name: 'Order placed' })).toBeInTheDocument();
    expect(screen.getByText(getOrderStatusCopy({ status: 'placed' }).subtitle)).toBeInTheDocument();
  });
});

