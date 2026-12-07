import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import InternalQuoteDetail from '../InternalQuoteDetail';
import * as useInternalDataModule from '@/hooks/useInternalData';

vi.mock('@/hooks/useInternalData', () => ({
  useQuoteDetailQuery: vi.fn(),
  useInvalidateInternalData: () => ({ invalidateQuote: vi.fn(), invalidateQuotes: vi.fn() }),
}));

vi.mock('@/lib/api', () => ({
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

// #555 & #564: calculatedPrice is per unit; standalone quotes add line tax +
// shipping, while order-backed quotes display authoritative orderSummary
// charges and format all currency amounts via formatINR(..., false).
describe('InternalQuoteDetail totals', () => {
  it('multiplies the unit price by quantity and formats with two decimals', () => {
    renderWith(baseItem);
    expect(screen.getByTestId('quote-unit-price')).toHaveTextContent('₹500.00');
    expect(screen.getByTestId('quote-line-subtotal')).toHaveTextContent('₹1,500.00');
    expect(screen.getByTestId('quote-line-tax')).toHaveTextContent('₹270.00');
    expect(screen.getByTestId('quote-line-shipping')).toHaveTextContent('₹40.00');
    // 1,500 + 270 tax + 40 shipping
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹1,810.00');
    expect(screen.getByTestId('quote-line-total').textContent).not.toContain('₹₹');
  });

  it('treats a missing or zero quantity as one', () => {
    renderWith({ ...baseItem, quantity: undefined, taxAmount: 90 });
    expect(screen.getByTestId('quote-line-subtotal')).toHaveTextContent('₹500.00');
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹630.00');
  });

  it('uses authoritative orderSummary delivery and total for a single-part order-backed quote with zero line shipping', () => {
    renderWith({
      ...baseItem,
      shippingPrice: 0,
      order: { id: 'ord-1', orderNumber: 'FW-1001' },
      orderSummary: {
        orderId: 'ord-1',
        orderNumber: 'FW-1001',
        partCount: 1,
        subtotal: 1500,
        taxAmount: 270,
        deliveryCost: 40,
        totalAmount: 1810,
      },
    });

    expect(screen.getByTestId('quote-line-subtotal')).toHaveTextContent('₹1,500.00');
    expect(screen.getByTestId('quote-line-tax')).toHaveTextContent('₹270.00');
    expect(screen.getByTestId('quote-line-shipping')).toHaveTextContent('₹40.00');
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹1,810.00');
    expect(screen.getByRole('link', { name: 'Order FW-1001' })).toHaveAttribute('href', '/dashboard/orders/ord-1');
  });

  it('keeps line subtotal distinct from orderSummary totals on a multi-part order-backed quote without double-counting', () => {
    renderWith({
      ...baseItem,
      shippingPrice: 0,
      order: { id: 'ord-2', orderNumber: 'FW-1002' },
      orderSummary: {
        orderId: 'ord-2',
        orderNumber: 'FW-1002',
        partCount: 2,
        subtotal: 2500,
        taxAmount: 450,
        deliveryCost: 40,
        totalAmount: 2990,
      },
    });

    expect(screen.getByTestId('quote-line-subtotal')).toHaveTextContent('₹1,500.00');
    expect(screen.getByTestId('quote-line-tax')).toHaveTextContent('₹270.00');
    expect(screen.getByTestId('order-summary-subtotal')).toHaveTextContent('₹2,500.00');
    expect(screen.getByTestId('order-summary-tax')).toHaveTextContent('₹450.00');
    expect(screen.getByTestId('order-summary-delivery')).toHaveTextContent('₹40.00');
    expect(screen.getByTestId('order-summary-total')).toHaveTextContent('₹2,990.00');
    expect(screen.getByRole('link', { name: 'Order FW-1002' })).toHaveAttribute('href', '/dashboard/orders/ord-2');
  });
});
