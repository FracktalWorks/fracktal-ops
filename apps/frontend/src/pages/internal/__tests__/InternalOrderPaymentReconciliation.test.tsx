import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, cleanup } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const baseOrder = {
  id: 'o1', orderNumber: 'FW-REC1', status: 'placed', deliveryMethod: 'standard', deliveryCost: 40,
  estimatedDays: 3, paymentMethod: 'upi', subtotal: 1000, taxAmount: 180, totalAmount: 1220,
  placedAt: '2026-11-28T06:00:00Z', updatedAt: '2026-11-28T06:00:00Z',
  reviewBeforePayment: true, reviewStage: 'needs_quote',
  customer: { id: 'c1', name: 'Asha Rao', email: 'asha@example.com', company: null },
  items: [{ id: 'i1', quantity: 1, unitPrice: 1000, totalPrice: 1000, fileName: 'gear.stl' }],
  quoteLineItems: [],
};
let currentOrder: any = baseOrder;

vi.mock('@/hooks/useInternalData', () => ({
  useOrderDetailQuery: () => ({ data: currentOrder, isLoading: false, error: null }),
  useInvalidateInternalData: () => ({ invalidateOrder: vi.fn(), invalidateOrders: vi.fn() }),
}));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));

import InternalOrderDetail from '../InternalOrderDetail';

const renderPage = () =>
  render(
    <MemoryRouter initialEntries={['/dashboard/orders/o1']}>
      <Routes>
        <Route path="/dashboard/orders/:id" element={<InternalOrderDetail />} />
      </Routes>
    </MemoryRouter>,
  );

describe('a payment the order could not take (#481)', () => {
  afterEach(() => {
    cleanup();
    currentOrder = baseOrder;
  });

  it('shows staff a banner with the amount, the gateway order and what to do', () => {
    currentOrder = {
      ...baseOrder,
      paymentReconciliation: [{
        id: 'log-1', paymentId: 'p1', gateway: 'razorpay', intentId: 'order_RZP123', amountPaise: 122000,
        orderStatus: 'placed', reason: 'late_capture_review_required',
        instructions: 'The order was not marked paid. Check this payment in the razorpay dashboard (order order_RZP123) and refund it there if needed.',
        createdAt: '2026-11-28T07:00:00Z',
      }],
    };
    renderPage();

    const banner = screen.getByTestId('payment-reconciliation');
    expect(banner).toHaveTextContent('late capture review required');
    expect(banner).toHaveTextContent('₹12.20');
    expect(banner).toHaveTextContent('order_RZP123');
    expect(banner).toHaveTextContent(/refund it there/);
  });

  it('names a second payment as such', () => {
    currentOrder = {
      ...baseOrder,
      status: 'paid',
      paymentReconciliation: [{
        id: 'log-2', paymentId: 'p2', gateway: 'razorpay', intentId: 'order_RZP2', amountPaise: 122000,
        orderStatus: 'paid', reason: 'duplicate_capture_on_paid_order',
        instructions: 'Duplicate capture on paid order; issue a manual refund in razorpay.',
        createdAt: null,
      }],
    };
    renderPage();
    expect(screen.getByTestId('payment-reconciliation')).toHaveTextContent('duplicate capture on paid order');
  });

  it('shows nothing when there is nothing to reconcile', () => {
    currentOrder = { ...baseOrder, paymentReconciliation: [] };
    renderPage();
    expect(screen.queryByTestId('payment-reconciliation')).not.toBeInTheDocument();
  });
});
