import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const order = {
  id: 'o1', orderNumber: 'FW-REVIEW', status: 'placed', deliveryMethod: 'courier', deliveryCost: 40,
  estimatedDays: 3, paymentMethod: 'pay_later', subtotal: 300, taxAmount: 54, totalAmount: 394,
  placedAt: '2026-10-14T06:00:00Z', updatedAt: '2026-10-14T06:00:00Z', reviewBeforePayment: true,
  customer: { id: 'c1', name: 'Asha Rao', email: 'asha@example.com' },
  items: [
    { id: 'aaaaaaaa-1', quantity: 1, unitPrice: 300, totalPrice: 300, fileName: 'impeller.stl',
      quoteLine: { dfmVerdict: 'consult', dfmScore: 61 }, reviewReason: 'DFM consult (score 61)',
      dfmFindings: [
        { check: 'thin_wall', severity: 'fail', text: 'Thin walls on 12.0% of the part (thinnest 0.60 mm, limit 0.80 mm)' },
        { check: 'overhang', severity: 'warn', text: 'Overhang on 32% of the surface beyond 45° — heavy supports' },
      ] },
    { id: 'bbbbbbbb-2', quantity: 1, unitPrice: 0, totalPrice: 0, fileName: null, quoteLine: null,
      reviewReason: "Couldn't be priced automatically: the mesh has gaps and is very detailed" },
  ],
  quoteLineItems: [],
};

vi.mock('@/hooks/useInternalData', () => ({
  useOrderDetailQuery: () => ({ data: order, isLoading: false, error: null, refetch: vi.fn() }),
  useInvalidateInternalData: () => ({ invalidateOrder: vi.fn(), invalidateOrders: vi.fn(), invalidateQuotes: vi.fn() }),
}));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));

import InternalOrderDetail from '../InternalOrderDetail';

describe('staff review of a submitted order', () => {
  it('shows each part with its DFM result, why it needs us, and its price or "Needs a quote"', () => {
    render(
      <MemoryRouter initialEntries={['/dashboard/orders/o1']}>
        <Routes><Route path="/dashboard/orders/:id" element={<InternalOrderDetail />} /></Routes>
      </MemoryRouter>,
    );
    expect(screen.getByTestId('dfm-aaaaaaaa-1')).toHaveTextContent(/DFM consult · 61/i);
    expect(screen.getByText('DFM consult (score 61)')).toBeInTheDocument();
    expect(screen.getByText('Needs a quote')).toBeInTheDocument();
    // The measurements behind the verdict, worst first.
    const findings = screen.getByTestId('dfm-findings-aaaaaaaa-1');
    expect(findings).toHaveTextContent(/thinnest 0.60 mm, limit 0.80 mm/);
    expect(findings).toHaveTextContent(/Overhang on 32% of the surface/);
    expect(screen.getByText(/the mesh has gaps/)).toBeInTheDocument();
    // A part with no stored name reads "Part 2", never a record id.
    expect(screen.getByText('Part 2')).toBeInTheDocument();
    expect(screen.queryByText(/Item bbbbbb/)).not.toBeInTheDocument();
  });
});
