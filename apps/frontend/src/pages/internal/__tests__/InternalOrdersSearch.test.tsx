import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';

const baseOrder = {
  deliveryMethod: 'pickup',
  paymentMethod: 'pay_later',
  subtotal: 500,
  taxAmount: 90,
  totalAmount: 590,
  estimatedDays: 3,
  placedAt: '2026-10-16T05:00:00Z',
  updatedAt: '2026-10-16T05:00:00Z',
  reviewBeforePayment: false,
  reviewStage: null,
  customer: { id: 'c1', name: 'Asha', email: 'asha@example.com' },
};

const mockOrders = [
  {
    ...baseOrder,
    id: 'ord-abs-direct',
    orderNumber: 'FW-ABS-1',
    status: 'in_production',
    items: [
      { id: 'i1', quantity: 1, unitPrice: 500, totalPrice: 500, materialName: 'ABS', processName: 'FDM', color: 'Black' },
    ],
  },
  {
    ...baseOrder,
    id: 'ord-abs-nested',
    orderNumber: 'FW-ABS-2',
    status: 'confirmed',
    items: [
      {
        id: 'i2',
        quantity: 1,
        unitPrice: 500,
        totalPrice: 500,
        jobItem: { material: { name: 'ABS (ABS)' }, processName: 'FDM', color: 'White' },
      },
    ],
  },
  {
    ...baseOrder,
    id: 'ord-pla',
    orderNumber: 'FW-PLA-3',
    status: 'in_production',
    items: [
      { id: 'i3', quantity: 1, unitPrice: 500, totalPrice: 500, materialName: 'PLA', processName: 'FDM', color: 'Red' },
    ],
  },
];

vi.mock('@/hooks/useInternalData', () => ({
  useOrdersQuery: () => ({ data: mockOrders, isLoading: false, isError: false }),
  useWorkQueueOrdersQuery: () => ({ data: { orders: mockOrders, total: mockOrders.length }, isLoading: false, isError: false }),
  useAwaitingCheckoutOrdersQuery: () => ({ data: [], isLoading: false, isError: false }),
  useNeedsQuoteOrdersQuery: () => ({ data: [], isLoading: false, isError: false }),
  useQuotesQuery: () => ({ data: [], isLoading: false, isError: false }),
}));

import InternalOrdersList from '../InternalOrdersList';

describe('InternalOrdersList material search (#619)', () => {
  it('searches direct materialName and nested jobItem.material.name case-insensitively and restores on clear', async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <InternalOrdersList />
      </MemoryRouter>
    );

    const searchInput = screen.getByPlaceholderText('Search by order no., customer, company or part...');
    expect(screen.getByText('FW-ABS-1')).toBeInTheDocument();
    expect(screen.getByText('FW-ABS-2')).toBeInTheDocument();
    expect(screen.getByText('FW-PLA-3')).toBeInTheDocument();

    // Case-insensitive query 'abs' matches both direct 'ABS' and nested 'ABS (ABS)'
    await user.type(searchInput, 'abs');
    expect(screen.getByText('FW-ABS-1')).toBeInTheDocument();
    expect(screen.getByText('FW-ABS-2')).toBeInTheDocument();
    expect(screen.queryByText('FW-PLA-3')).not.toBeInTheDocument();

    // Full label query 'ABS (ABS)' matches the nested label
    await user.clear(searchInput);
    await user.type(searchInput, 'ABS (ABS)');
    expect(screen.queryByText('FW-ABS-1')).not.toBeInTheDocument();
    expect(screen.getByText('FW-ABS-2')).toBeInTheDocument();

    // Non-matching search shows empty search message, and clearing restores all rows
    await user.clear(searchInput);
    await user.type(searchInput, 'PEEK');
    expect(screen.getByText('No results match your search')).toBeInTheDocument();

    await user.clear(searchInput);
    expect(screen.getByText('FW-ABS-1')).toBeInTheDocument();
    expect(screen.getByText('FW-ABS-2')).toBeInTheDocument();
    expect(screen.getByText('FW-PLA-3')).toBeInTheDocument();
    expect(screen.queryByText('No results match your search')).not.toBeInTheDocument();
  });

  it('treats whitespace-only search as empty and combines material search with the stage tab', async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <InternalOrdersList />
      </MemoryRouter>
    );

    const searchInput = screen.getByPlaceholderText('Search by order no., customer, company or part...');
    await user.type(searchInput, '   ');
    expect(screen.getByText('FW-ABS-1')).toBeInTheDocument();
    expect(screen.getByText('FW-ABS-2')).toBeInTheDocument();
    expect(screen.getByText('FW-PLA-3')).toBeInTheDocument();
    expect(screen.queryByText('No results match your search')).not.toBeInTheDocument();

    // The In production tab, searched for ABS
    await user.click(screen.getByTestId('tab-in_production'));
    const tabSearch = screen.getByPlaceholderText('Search by order no., customer, company or part...');
    await user.type(tabSearch, 'ABS');
    expect(screen.getByText('FW-ABS-1')).toBeInTheDocument();
    expect(screen.queryByText('FW-ABS-2')).not.toBeInTheDocument();
    expect(screen.queryByText('FW-PLA-3')).not.toBeInTheDocument();

    // Clearing restores all orders in the active tab
    await user.clear(tabSearch);
    expect(screen.getByText('FW-ABS-1')).toBeInTheDocument();
    expect(screen.getByText('FW-PLA-3')).toBeInTheDocument();
    expect(screen.queryByText('FW-ABS-2')).not.toBeInTheDocument();
  });
});

