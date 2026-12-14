import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import InternalDashboard from '../InternalDashboard';

vi.mock('@/hooks/useInternalData', () => ({
  useQuotesQuery: () => ({
    isLoading: false,
    data: {
      items: [
        {
          id: 'q-1',
          quoteGroupId: 'grp-1',
          calculatedPrice: 1500,
          quantity: 1,
          taxAmount: 270,
          shippingPrice: 40,
          status: 'sent',
          createdAt: new Date().toISOString(),
          customer: { name: 'Asha' },
          order: null,
        },
      ],
    },
  }),
  useOrdersQuery: () => ({
    isLoading: false,
    data: {
      orders: [
        {
          id: 'ord-1',
          orderNumber: 'FW-1001',
          status: 'in_production',
          reviewStage: null,
          totalAmount: 100000,
          placedAt: new Date().toISOString(),
          customer: { name: 'Ravi' },
          items: [{ id: 'oi-1', quantity: 1, unitPrice: 100000, totalPrice: 100000 }],
        },
      ],
    },
  }),
}));

describe('InternalDashboard currency formatting (#584)', () => {
  it('formats pipeline, quote, and order totals with formatINR (2 decimals, Indian grouping)', () => {
    render(
      <MemoryRouter>
        <InternalDashboard />
      </MemoryRouter>,
    );

    expect(screen.getByTestId('dashboard-pipeline-value')).toHaveTextContent('₹1,810.00');
    expect(screen.getAllByText('₹1,810.00').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('₹1,00,000.00')).toBeInTheDocument();
  });
});
