import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import InternalQuoteDetail from '../InternalQuoteDetail';
import * as useInternalDataModule from '@/hooks/useInternalData';

vi.mock('@/hooks/useInternalData', () => ({
  useQuoteDetailQuery: vi.fn(),
  useQuoteGroupQuery: vi.fn(),
  useInvalidateInternalData: () => ({
    invalidateQuote: vi.fn(), invalidateQuoteGroup: vi.fn(), invalidateQuotes: vi.fn(),
  }),
}));

vi.mock('@/lib/api', () => ({
  sendQuote: vi.fn(),
}));

type QuoteDetailResult = ReturnType<typeof useInternalDataModule.useQuoteDetailQuery>;
type QuoteGroupResult = ReturnType<typeof useInternalDataModule.useQuoteGroupQuery>;

const baseItem = {
  id: 'q_1',
  quoteGroupId: null,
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

function renderWith(
  item: Record<string, unknown>,
  group: { data?: unknown; isLoading?: boolean; error?: unknown },
) {
  vi.mocked(useInternalDataModule.useQuoteDetailQuery).mockReturnValue({
    data: item, isLoading: false, error: null,
  } as unknown as QuoteDetailResult);
  vi.mocked(useInternalDataModule.useQuoteGroupQuery).mockReturnValue({
    data: group.data, isLoading: group.isLoading ?? false, error: group.error ?? null,
  } as unknown as QuoteGroupResult);
  render(
    <MemoryRouter initialEntries={['/dashboard/quotes/q_1']}>
      <Routes>
        <Route path="/dashboard/quotes/:id" element={<InternalQuoteDetail />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('InternalQuoteDetail totals', () => {
  beforeEach(() => vi.clearAllMocks());

  // #555: calculatedPrice is per unit; this part's subtotal multiplies it by quantity.
  it("shows the unit price and this part's subtotal for its quantity", () => {
    renderWith(baseItem, {
      data: { items: [{ id: 'q_1' }], subtotal: 1500, taxAmount: 270, shippingPrice: 40, total: 1810 },
    });
    expect(screen.getByTestId('quote-unit-price')).toHaveTextContent('₹500.00');
    expect(screen.getByTestId('quote-line-subtotal')).toHaveTextContent('₹1,500.00');
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹1,810.00');
  });

  it('looks up the quote by its group, or by its own id when it has none', () => {
    renderWith(baseItem, { isLoading: true });
    expect(vi.mocked(useInternalDataModule.useQuoteGroupQuery)).toHaveBeenLastCalledWith('q_1');
    expect(screen.getByTestId('quote-total-loading')).toBeInTheDocument();
  });

  it('uses the group id when the line has one', () => {
    renderWith({ ...baseItem, quoteGroupId: 'grp_9' }, { isLoading: true });
    expect(vi.mocked(useInternalDataModule.useQuoteGroupQuery)).toHaveBeenLastCalledWith('grp_9');
  });

  // #564: an order's quote is charged the order's delivery cost, not the line's
  // own shipping (0); the page shows what the customer's quote page shows.
  it('shows the order quote total the customer pays, with the order delivery cost', () => {
    renderWith({ ...baseItem, order: { id: 'ord_1', orderNumber: 'FW-1' }, shippingPrice: 0 }, {
      data: { items: [{ id: 'q_1' }], subtotal: 1500, taxAmount: 270, shippingPrice: 150, total: 1920 },
    });
    expect(screen.getByTestId('quote-shipping')).toHaveTextContent('₹150.00');
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹1,920.00');
  });

  it('labels a multi-part quote as the whole quote', () => {
    renderWith({ ...baseItem, quoteGroupId: 'grp_9' }, {
      data: { items: [{ id: 'q_1' }, { id: 'q_2' }], subtotal: 1650, taxAmount: 297, shippingPrice: 40, total: 1987 },
    });
    expect(screen.getByTestId('quote-whole')).toHaveTextContent('Whole quote (2 parts)');
    expect(screen.getByTestId('quote-whole')).toHaveTextContent('₹1,650.00');
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹1,987.00');
  });

  it('totals the quote itself when the endpoint has no total field', () => {
    renderWith(baseItem, {
      data: { items: [{ id: 'q_1' }], subtotal: 1500, taxAmount: 270, shippingPrice: 40 },
    });
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹1,810.00');
  });

  it('falls back to this part only, and says so, if the quote total fails to load', () => {
    renderWith(baseItem, { error: new Error('HTTP 500') });
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹1,810.00');
    expect(screen.getByTestId('quote-total-error')).toHaveTextContent("Couldn't load the quote total");
  });

  it('treats a missing quantity as one', () => {
    renderWith({ ...baseItem, quantity: undefined, taxAmount: 90 }, { error: new Error('x') });
    expect(screen.getByTestId('quote-line-subtotal')).toHaveTextContent('₹500.00');
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹630.00');
  });
});
