import { describe, it, expect, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';

const baseOrder = {
  deliveryMethod: 'pickup',
  paymentMethod: 'online',
  subtotal: 500,
  taxAmount: 90,
  totalAmount: 590,
  estimatedDays: 3,
  placedAt: '2026-12-20T05:00:00Z',
  updatedAt: '2026-12-20T05:00:00Z',
  reviewBeforePayment: false,
  reviewStage: null,
  productionBlockedReason: null,
  customer: { id: 'c1', name: 'Asha', email: 'asha@example.com' },
  items: [{ id: 'i1', totalPrice: 500 }],
};

let mockOrders: Array<Record<string, unknown>> = [];

vi.mock('@/hooks/useInternalData', () => ({
  useOrdersQuery: () => ({ data: mockOrders, isLoading: false, isError: false }),
  useWorkQueueOrdersQuery: () => ({ data: { orders: mockOrders, total: mockOrders.length }, isLoading: false, isError: false }),
  useAwaitingCheckoutOrdersQuery: () => ({ data: [], isLoading: false, isError: false }),
  useNeedsQuoteOrdersQuery: () => ({ data: [], isLoading: false, isError: false }),
  useQuotesQuery: () => ({ data: [], isLoading: false, isError: false }),
}));

import InternalOrdersList from '../InternalOrdersList';

function renderList(path = '/dashboard/orders') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <InternalOrdersList />
    </MemoryRouter>
  );
}

// The old status filter had its own label map, missing paid/pending_payment/
// cancelled/refunded, so it listed raw values like "pending_payment". The
// stage pills and tabs read the one label map (statusLabels.ts).
describe('Orders & quotes: statuses in words', () => {
  it('names pending_payment and paid orders in words, not raw values', () => {
    mockOrders = [
      { ...baseOrder, id: 'o1', orderNumber: 'FW-1', status: 'pending_payment', productionBlockedReason: 'no payment yet' },
      { ...baseOrder, id: 'o2', orderNumber: 'FW-2', status: 'paid' },
    ];
    renderList();

    const table = screen.getByRole('table');
    expect(within(screen.getByText('FW-1').closest('tr')!).getByText('Awaiting payment')).toBeInTheDocument();
    expect(within(screen.getByText('FW-2').closest('tr')!).getByText('Ready for production')).toBeInTheDocument();
    expect(table.textContent).not.toMatch(/pending_payment|_/);
    expect(screen.getByRole('tablist').textContent).not.toMatch(/_/);
  });

  it('labels cancelled and refunded orders too, under Closed', async () => {
    mockOrders = [
      { ...baseOrder, id: 'o3', orderNumber: 'FW-3', status: 'cancelled' },
      { ...baseOrder, id: 'o4', orderNumber: 'FW-4', status: 'refunded' },
    ];
    renderList();
    await userEvent.setup().click(screen.getByTestId('tab-closed'));

    expect(within(screen.getByText('FW-3').closest('tr')!).getByText('Cancelled')).toBeInTheDocument();
    expect(within(screen.getByText('FW-4').closest('tr')!).getByText('Refunded')).toBeInTheDocument();
  });

  it('an old ?filter=pending_payment link with nothing waiting names the tab in words', () => {
    mockOrders = [{ ...baseOrder, id: 'o5', orderNumber: 'FW-5', status: 'paid' }];
    renderList('/dashboard/orders?filter=pending_payment');

    expect(screen.getByText('No requests in the Awaiting payment tab right now.')).toBeInTheDocument();
  });
});
