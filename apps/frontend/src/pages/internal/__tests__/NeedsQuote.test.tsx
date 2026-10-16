import { describe, it, expect, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

// Without email (#395) the app itself tells staff which submitted orders need a quote.
const base = { deliveryMethod: 'pickup', paymentMethod: 'pay_later', subtotal: 0, taxAmount: 0, estimatedDays: 3,
  placedAt: '2026-10-16T05:00:00Z', updatedAt: '2026-10-16T05:00:00Z', items: [], customer: { id: 'c', name: 'Asha', email: 'a@x.in' } };
const orders = [
  { ...base, id: 'o1', orderNumber: 'FW-NEW', status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote', totalAmount: 900 },
  { ...base, id: 'o2', orderNumber: 'FW-SENT', status: 'placed', reviewBeforePayment: true, reviewStage: 'quote_sent', totalAmount: 900 },
  { ...base, id: 'o3', orderNumber: 'FW-PROD', status: 'in_production', reviewStage: null, totalAmount: 500 },
];

vi.mock('@/hooks/useInternalData', () => ({
  useOrdersQuery: () => ({ data: orders, isLoading: false, error: null }),
  useAwaitingCheckoutOrdersQuery: () => ({ data: [], isLoading: false, error: null }),
  useQuotesQuery: () => ({ data: [], isLoading: false, error: null }),
}));

import InternalOrdersList from '../InternalOrdersList';
import InternalDashboard from '../InternalDashboard';

describe('submitted orders waiting for a quote', () => {
  it('Orders list: a stage badge instead of a bare "Placed", and a Needs quote count', () => {
    render(<MemoryRouter><InternalOrdersList /></MemoryRouter>);
    expect(screen.getByTestId('review-stage-needs_quote')).toHaveTextContent('Needs quote');
    expect(screen.getByTestId('review-stage-quote_sent')).toHaveTextContent('Quote sent');
    expect(screen.getByRole('option', { name: 'Needs quote (1)' })).toBeInTheDocument();
  });

  it('?filter=needs_quote shows only the orders waiting on us', () => {
    render(<MemoryRouter initialEntries={['/dashboard/orders?filter=needs_quote']}><InternalOrdersList /></MemoryRouter>);
    expect(screen.getByText('FW-NEW')).toBeInTheDocument();
    expect(screen.queryByText('FW-SENT')).not.toBeInTheDocument();
    expect(screen.queryByText('FW-PROD')).not.toBeInTheDocument();
  });

  it('Dashboard: a banner that opens the filtered list, and rows open their order', () => {
    render(<MemoryRouter><InternalDashboard /></MemoryRouter>);
    const banner = screen.getByTestId('needs-quote-banner');
    expect(banner).toHaveTextContent('1 submitted order needs a quote');
    expect(banner).toHaveAttribute('href', '/dashboard/orders?filter=needs_quote');
    const row = screen.getByText('FW-NEW').closest('a')!;
    expect(row).toHaveAttribute('href', '/dashboard/orders/o1');
    expect(within(row).getByTestId('review-stage-needs_quote')).toBeInTheDocument();
  });
});
