import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import InternalDashboard from '../InternalDashboard';

// useQuotesQuery/useOrdersQuery resolve to plain arrays (useInternalData.ts
// unwraps `data.quotes` / `data.orders`). Totals are in RUPEES, so the page
// must call formatINR(amount, false).
vi.mock('@/hooks/useInternalData', () => ({
  // The dashboard's Waiting on customer panel (#597); empty here.
  useFollowUpsQuery: () => ({
    data: { items: [], thresholdBusinessDays: 3, needsFollowUp: 0, truncated: false }, isLoading: false, isError: false,
  }),
  useQuotesQuery: () => ({
    isLoading: false,
    data: [
      {
        id: 'q-1',
        quoteGroupId: 'grp-1',
        fileName: 'bracket.stl',
        calculatedPrice: 1234.5,
        quantity: 2,
        status: 'sent',
        createdAt: new Date().toISOString(),
        customer: { name: 'Asha' },
        order: null,
        project: null,
        material: null,
      },
    ],
  }),
  useNeedsQuoteOrdersQuery: () => ({
    isLoading: false,
    data: [],
  }),
  useOrdersQuery: () => ({
    isLoading: false,
    data: [
      {
        id: 'ord-1',
        orderNumber: 'FW-1001',
        // Paid and not sent yet: on Today's "Ready for production" list,
        // which shows each order's total.
        status: 'confirmed',
        reviewStage: null,
        productionBlockedReason: null,
        totalAmount: 100000,
        placedAt: new Date().toISOString(),
        customer: { name: 'Ravi' },
        items: [{ id: 'oi-1', quantity: 1, unitPrice: 100000, totalPrice: 100000 }],
      },
    ],
  }),
  useWorkQueueOrdersQuery: () => ({
    isLoading: false,
    data: { orders: [
      {
        id: 'ord-1',
        orderNumber: 'FW-1001',
        // Paid and not sent yet: on Today's "Ready for production" list,
        // which shows each order's total.
        status: 'confirmed',
        reviewStage: null,
        productionBlockedReason: null,
        totalAmount: 100000,
        placedAt: new Date().toISOString(),
        customer: { name: 'Ravi' },
        items: [{ id: 'oi-1', quantity: 1, unitPrice: 100000, totalPrice: 100000 }],
      },
    ], total: 1 },
  }),
}));

describe('InternalDashboard currency formatting (#584)', () => {
  it('formats pipeline, quote, and order totals as rupees with 2 decimals and Indian grouping', () => {
    render(
      <MemoryRouter>
        <InternalDashboard />
      </MemoryRouter>,
    );

    // 1234.5 x 2 = 2469 rupees, not 24.69 (paise) and not "2,469" (no decimals).
    expect(screen.getByTestId('dashboard-pipeline-value')).toHaveTextContent(/^₹2,469\.00$/);
    expect(screen.getByText(/1 part · ₹1,00,000\.00/)).toBeInTheDocument();
    expect(screen.queryByText(/₹1,000\.00/)).not.toBeInTheDocument();
  });
});
