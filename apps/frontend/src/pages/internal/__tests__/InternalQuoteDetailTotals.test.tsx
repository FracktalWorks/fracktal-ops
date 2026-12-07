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

// #555: calculatedPrice is per unit; the line total multiplies it by quantity,
// as the backend does (quotes.py), and adds the line's tax and shipping.
describe('InternalQuoteDetail totals', () => {
  it('multiplies the unit price by quantity', () => {
    renderWith(baseItem);
    expect(screen.getByTestId('quote-unit-price')).toHaveTextContent('₹500');
    expect(screen.getByTestId('quote-line-subtotal')).toHaveTextContent('₹1,500');
    // 1,500 + 270 tax + 40 shipping
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹1,810');
  });

  it('treats a missing quantity as one', () => {
    renderWith({ ...baseItem, quantity: undefined, taxAmount: 90 });
    expect(screen.getByTestId('quote-line-subtotal')).toHaveTextContent('₹500');
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹630');
  });
});
