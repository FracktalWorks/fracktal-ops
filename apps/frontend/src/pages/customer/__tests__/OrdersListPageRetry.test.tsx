import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import OrdersListPage from '../OrdersListPage';
import * as razorpayLib from '@/lib/razorpay';
import { useCustomerAuthStore } from '@/store/authStore';


const mockNavigate = vi.fn();
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom');
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/api')>()),
  getAuthHeaders: () => ({ Authorization: 'Bearer mock-token' }),
}));

describe('OrdersListPage — Retry Payment & Navigation Propagation', () => {
  const mockOrders = [
    {
      id: 'order-pending-1',
      orderNumber: 'FW-PEND-01',
      status: 'pending_payment',
      totalAmount: 2000,
      placedAt: new Date().toISOString(),
      items: [{ id: 'item-1', quantity: 1 }],
    },
    {
      id: 'order-paid-2',
      orderNumber: 'FW-PAID-02',
      status: 'paid',
      totalAmount: 3500,
      placedAt: new Date().toISOString(),
      items: [{ id: 'item-2', quantity: 2 }],
    },
    {
      id: 'order-prod-3',
      orderNumber: 'FW-PROD-03',
      status: 'in_production',
      totalAmount: 1200,
      placedAt: new Date().toISOString(),
      items: [{ id: 'item-3', quantity: 1 }],
    },
  ];

  beforeEach(() => {
    vi.clearAllMocks();
    useCustomerAuthStore.setState({ user: { id: 'cust-1', email: 'test@example.com' } as any });

    // Mock window.fetch
    window.fetch = vi.fn().mockImplementation(async (url: string | URL | globalThis.Request) => {
      const urlStr = url.toString();
      let returnedOrders = mockOrders;
      if (urlStr.includes('status_filter=model_confirmed')) {
        returnedOrders = mockOrders.filter(o => o.status === 'model_confirmed');
      } else {
        returnedOrders = mockOrders.filter(o => o.status !== 'model_confirmed');
      }
      return {
        ok: true,
        json: async () => ({ orders: returnedOrders }),
      };
    }) as any;
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  function renderOrdersListPage() {
    return render(
      <MemoryRouter>
        <OrdersListPage />
      </MemoryRouter>
    );
  }

  it('while online payment is paused, no order card offers Retry Payment or Pay now', async () => {
    (globalThis as any).__onlinePayments = false;
    try {
      renderOrdersListPage();
      await waitFor(() => expect(screen.getByText('FW-PEND-01')).toBeInTheDocument());
      expect(screen.queryByRole('button', { name: /retry payment|pay now/i })).not.toBeInTheDocument();
    } finally {
      delete (globalThis as any).__onlinePayments;
    }
  });

  it('renders Retry Payment button only for orders with pending_payment status', async () => {
    renderOrdersListPage();

    await waitFor(() => {
      expect(screen.getByText('FW-PEND-01')).toBeInTheDocument();
      expect(screen.getByText('FW-PAID-02')).toBeInTheDocument();
      expect(screen.getByText('FW-PROD-03')).toBeInTheDocument();
    });

    const retryButtons = screen.getAllByRole('button', { name: /retry payment/i });
    expect(retryButtons).toHaveLength(1);
  });

  it('clicking order card navigates to order details', async () => {
    renderOrdersListPage();

    await waitFor(() => {
      expect(screen.getByText('FW-PAID-02')).toBeInTheDocument();
    });

    const paidCard = screen.getByText('FW-PAID-02').closest('div[class*="cursor-pointer"]');
    expect(paidCard).toBeTruthy();
    fireEvent.click(paidCard!);

    expect(mockNavigate).toHaveBeenCalledWith('/order/order-paid-2');
  });

  it('clicking Retry Payment calls stopPropagation and does NOT navigate to order details', async () => {
    let resolveRetry!: (val: boolean) => void;
    const retryPromise = new Promise<boolean>((resolve) => {
      resolveRetry = resolve;
    });

    const retrySpy = vi.spyOn(razorpayLib, 'processPaymentRetry').mockReturnValueOnce(retryPromise);

    renderOrdersListPage();

    await waitFor(() => {
      expect(screen.getByText('FW-PEND-01')).toBeInTheDocument();
    });

    const retryBtn = screen.getByRole('button', { name: /retry payment/i });
    fireEvent.click(retryBtn);

    // Confirm retry logic was triggered
    expect(retrySpy).toHaveBeenCalledWith(
      'order-pending-1',
      expect.stringContaining('/api'),
      {},
      expect.any(Function),
    );

    // CRITICAL REQUIREMENT: stopPropagation was used, navigate must NOT have been called!
    expect(mockNavigate).not.toHaveBeenCalled();

    // Button should be disabled during in-flight retry
    expect(retryBtn).toBeDisabled();

    // Complete retry
    resolveRetry(true);
  });
});
