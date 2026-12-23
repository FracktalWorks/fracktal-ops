import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

// FW-1A139B59292 (2026-10-26): 3 of 4 parts priced. The approve dialog said
// "Total" for a sum without the fourth part, and prices read ₹2,341.1.
const order = {
  id: 'o1', orderNumber: 'FW-1A139B59292', status: 'placed', deliveryMethod: 'pickup', deliveryCost: 0,
  estimatedDays: 3, paymentMethod: 'pay_later', subtotal: 5732.98, taxAmount: 1031.94, totalAmount: 6764.92,
  placedAt: '2026-10-14T09:19:23Z', updatedAt: '2026-10-14T09:19:23Z',
  customer: { id: 'c1', name: 'Pavan', email: 'p@example.com', company: 'XYZ.Co' },
  items: [
    { id: 'i1', quantity: 1, unitPrice: 2341.1, totalPrice: 2341.1, fileName: 'Stanford_Bunny.stl', quoteLine: { id: 'q1' },
      // Saved 12-13 Oct 2026 with the slicer's 403 page inside.
      reviewReason: 'Provisional estimate: (error: rejected (403): <html><head><title>403 Forbidden</title></head><body><h1>Error: Forbidden</h1></body></html> )' },
    { id: 'i2', quantity: 1, unitPrice: 0, totalPrice: 0, fileName: 'ratata.stl' },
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

describe('an order with a part still to price', () => {
  it('calls the total "so far" in the approve dialog and shows paise', () => {
    render(
      <MemoryRouter initialEntries={['/dashboard/orders/o1']}>
        <Routes>
          <Route path="/dashboard/orders/:id" element={<InternalOrderDetail />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getByText('₹2,341.10')).toBeInTheDocument();
    // A saved review reason shows words, not an error page's markup.
    expect(screen.getByText(/403 Forbidden Error: Forbidden/)).toBeInTheDocument();
    expect(document.body.textContent).not.toContain('<html>');

    fireEvent.click(screen.getByRole('button', { name: /approve & create quote/i }));
    const dialog = screen.getByRole('alertdialog');
    expect(dialog).toHaveTextContent('Total so far');
    expect(dialog).toHaveTextContent('2 (1 priced)');
    expect(screen.getByTestId('approve-total')).toHaveTextContent('₹6,764.92');
  });
});
