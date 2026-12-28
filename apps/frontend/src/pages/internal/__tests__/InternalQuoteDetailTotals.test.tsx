import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import InternalQuoteDetail from '../InternalQuoteDetail';
import * as useInternalDataModule from '@/hooks/useInternalData';

vi.mock('@/hooks/useInternalData', () => ({
  useQuoteDetailQuery: vi.fn(),
  useQuoteGroupQuery: () => ({ data: undefined }),
  useInvalidateInternalData: () => ({ invalidateQuote: vi.fn(), invalidateQuotes: vi.fn() }),
}));

vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/api')>()),
  sendQuote: vi.fn(),
}));

const baseItem = {
  id: 'q_1',
  customer: { name: 'Jane Doe', email: 'jane@example.com' },
  order: null,
  fileName: 'bracket.stl',
  calculatedPrice: 500,
  taxAmount: 270, // already the whole line: 500 x 3 x 18%
  shippingPrice: 40,
  createdAt: new Date().toISOString(),
  status: 'draft',
  statusUpdatedAt: null,
  material: { name: 'PLA' },
  process: { name: 'FDM' },
  machine: null,
  quantity: 3,
  supportType: 'none',
};

function renderWith(item: Record<string, unknown>) {
  vi.mocked(useInternalDataModule.useQuoteDetailQuery).mockReturnValue({
    data: item, isLoading: false, error: null,
  } as unknown as ReturnType<typeof useInternalDataModule.useQuoteDetailQuery>);
  render(
    <MemoryRouter initialEntries={['/dashboard/quotes/q_1']}>
      <Routes>
        <Route path="/dashboard/quotes/:id" element={<InternalQuoteDetail />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('InternalQuoteDetail totals', () => {
  // #555: calculatedPrice is per unit; the part's total multiplies it by quantity,
  // as the backend does (quotes.py), and adds the line's tax and shipping.
  it('multiplies the unit price by quantity', () => {
    renderWith(baseItem);
    expect(screen.getByTestId('quote-unit-price')).toHaveTextContent('₹500.00');
    expect(screen.getByTestId('quote-line-subtotal')).toHaveTextContent('₹1,500.00');
    // 1,500 + 270 tax + 40 shipping, two decimals
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹1,810.00');
    expect(screen.queryByTestId('quote-order-total')).not.toBeInTheDocument();
  });

  it('treats a missing quantity as one', () => {
    renderWith({ ...baseItem, quantity: undefined, taxAmount: 90 });
    expect(screen.getByTestId('quote-line-subtotal')).toHaveTextContent('₹500.00');
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹630.00');
  });

  // #564: a part of an order has no shipping of its own; the customer pays the
  // order, which adds the other parts, GST and the delivery cost. The page
  // shows that total next to this part's own figures.
  it("shows the order's total next to this part on an order", () => {
    renderWith({
      ...baseItem,
      shippingPrice: 0,
      order: { id: 'ord_1', orderNumber: 'FW-2026-001', status: 'placed', totalAmount: 1920 },
    });
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹1,770.00'); // this part: 1500 + 270
    const orderTotal = screen.getByTestId('quote-order-total');
    expect(orderTotal).toHaveTextContent('Order FW-2026-001 total now');
    expect(orderTotal).toHaveTextContent('₹1,920.00');
    // The order's state, not a promise of what is paid: a cancelled or
    // review order may never be charged this figure.
    expect(screen.getByTestId('quote-order-total-caption')).toHaveTextContent("The order's current total");
    expect(screen.getByTestId('quote-order-total-caption')).toHaveTextContent('(order placed)');
  });

  it('names the order status, e.g. cancelled, beside its total', () => {
    renderWith({
      ...baseItem,
      order: { id: 'ord_1', orderNumber: 'FW-2026-001', status: 'cancelled', totalAmount: 1920 },
    });
    expect(screen.getByTestId('quote-order-total-caption')).toHaveTextContent('(order cancelled)');
  });

  it('shows no order total when the order has none (older responses)', () => {
    renderWith({ ...baseItem, order: { id: 'ord_1', orderNumber: 'FW-2026-001', status: 'placed' } });
    expect(screen.queryByTestId('quote-order-total')).not.toBeInTheDocument();
  });

  it('shows persisted order subtotal, GST, and delivery breakdown when present', () => {
    renderWith({
      ...baseItem,
      shippingPrice: 0,
      order: {
        id: 'ord_1',
        orderNumber: 'FW-2026-001',
        status: 'placed',
        subtotal: 2000,
        taxAmount: 360,
        deliveryCost: 40,
        totalAmount: 2400,
      },
    });
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹1,770.00');
    expect(screen.getByTestId('quote-order-subtotal')).toHaveTextContent('₹2,000.00');
    expect(screen.getByTestId('quote-order-tax')).toHaveTextContent('₹360.00');
    expect(screen.getByTestId('quote-order-delivery')).toHaveTextContent('₹40.00');
    expect(screen.getByTestId('quote-order-total')).toHaveTextContent('₹2,400.00');
  });
});
