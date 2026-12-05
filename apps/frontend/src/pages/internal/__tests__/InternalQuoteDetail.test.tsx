import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const { useQuoteDetailQueryMock } = vi.hoisted(() => ({
  useQuoteDetailQueryMock: vi.fn(),
}));

vi.mock('@/hooks/useInternalData', () => ({
  useQuoteDetailQuery: useQuoteDetailQueryMock,
  useInvalidateInternalData: () => ({ invalidateQuote: vi.fn(), invalidateQuotes: vi.fn() }),
}));

vi.mock('@/lib/api', () => ({
  sendQuote: vi.fn(),
}));

import InternalQuoteDetail from '../InternalQuoteDetail';

function makeQuote(overrides: Record<string, unknown> = {}) {
  return {
    id: 'q-555',
    customer: { name: 'Asha Rao', company: 'Acme', email: 'asha@example.com' },
    order: null,
    fileName: 'bracket.stl',
    pricedByHand: false,
    calculatedPrice: 200,
    taxAmount: 25,
    shippingPrice: 50,
    quantity: 10,
    status: 'draft',
    statusUpdatedAt: null,
    createdAt: '2026-12-01T10:00:00Z',
    material: { name: 'PLA' },
    process: { name: 'FDM' },
    machine: { name: 'Julia' },
    supportType: 'none',
    ...overrides,
  };
}

function renderDetail() {
  return render(
    <MemoryRouter initialEntries={['/dashboard/quote/q-555']}>
      <Routes>
        <Route path="/dashboard/quote/:id" element={<InternalQuoteDetail />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('InternalQuoteDetail (#555)', () => {
  beforeEach(() => {
    useQuoteDetailQueryMock.mockReset();
  });

  it('displays calculatedPrice × quantity (₹2,000) and total ₹2,075 for 10 units', () => {
    useQuoteDetailQueryMock.mockReturnValue({
      data: makeQuote({ calculatedPrice: 200, quantity: 10, taxAmount: 25, shippingPrice: 50 }),
      isLoading: false,
      error: null,
    });

    renderDetail();

    expect(screen.getByTestId('quote-line-price')).toHaveTextContent('₹2,000');
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹2,075');
  });

  it('displays ₹200 and ₹275 for 1 unit', () => {
    useQuoteDetailQueryMock.mockReturnValue({
      data: makeQuote({ calculatedPrice: 200, quantity: 1, taxAmount: 25, shippingPrice: 50, pricedByHand: true }),
      isLoading: false,
      error: null,
    });

    renderDetail();

    expect(screen.getByText('Price (entered by hand)')).toBeInTheDocument();
    expect(screen.getByTestId('quote-line-price')).toHaveTextContent('₹200');
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹275');
  });

  it('falls back to 1 unit when quantity is missing or zero', () => {
    useQuoteDetailQueryMock.mockReturnValue({
      data: makeQuote({ calculatedPrice: 200, quantity: 0, taxAmount: 25, shippingPrice: 50 }),
      isLoading: false,
      error: null,
    });

    renderDetail();

    expect(screen.getByTestId('quote-line-price')).toHaveTextContent('₹200');
    expect(screen.getByTestId('quote-line-total')).toHaveTextContent('₹275');
  });
});
