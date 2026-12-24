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
  customer: { id: 'c1', name: 'Asha', email: 'asha@example.com' },
  items: [],
};

let mockOrders: Array<Record<string, unknown>> = [];

vi.mock('@/hooks/useInternalData', () => ({
  useOrdersQuery: () => ({ data: mockOrders, isLoading: false, error: null }),
  useAwaitingCheckoutOrdersQuery: () => ({ data: [], isLoading: false, error: null }),
  useNeedsQuoteOrdersQuery: () => ({ data: [], isLoading: false, error: null }),
}));

import InternalOrdersList from '../InternalOrdersList';

function renderList(path = '/dashboard/orders') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <InternalOrdersList />
    </MemoryRouter>
  );
}

// The status filter had its own label map, missing paid/pending_payment/
// cancelled/refunded, so it listed raw values like "pending_payment".
describe('InternalOrdersList status filter labels', () => {
  it('names pending_payment and paid orders in words, not raw values', () => {
    mockOrders = [
      { ...baseOrder, id: 'o1', orderNumber: 'FW-1', status: 'pending_payment' },
      { ...baseOrder, id: 'o2', orderNumber: 'FW-2', status: 'paid' },
    ];
    renderList();

    const filter = screen.getByLabelText('Filter orders by status');
    const options = within(filter).getAllByRole('option').map((o) => o.textContent?.trim());

    expect(options).toContain('Awaiting payment');
    expect(options).toContain('Paid');
    expect(options).not.toContain('pending_payment');
    expect(options).not.toContain('paid');
    expect(options.some((o) => o?.includes('_'))).toBe(false);
  });

  it('labels cancelled and refunded orders too', async () => {
    mockOrders = [
      { ...baseOrder, id: 'o3', orderNumber: 'FW-3', status: 'cancelled' },
      { ...baseOrder, id: 'o4', orderNumber: 'FW-4', status: 'refunded' },
    ];
    renderList();

    const filter = screen.getByLabelText('Filter orders by status');
    expect(within(filter).getByRole('option', { name: 'Cancelled' })).toHaveValue('cancelled');
    expect(within(filter).getByRole('option', { name: 'Refunded' })).toHaveValue('refunded');

    await userEvent.setup().selectOptions(filter, 'cancelled');
    expect(screen.getByText('FW-3')).toBeInTheDocument();
    expect(screen.queryByText('FW-4')).not.toBeInTheDocument();
  });

  it('says which status has no orders in words, mid-sentence', () => {
    mockOrders = [{ ...baseOrder, id: 'o5', orderNumber: 'FW-5', status: 'paid' }];
    renderList('/dashboard/orders?filter=pending_payment');

    expect(screen.getByText('No awaiting payment orders')).toBeInTheDocument();
  });
});
