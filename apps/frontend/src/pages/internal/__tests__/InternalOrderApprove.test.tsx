import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const order = {
  id: 'o1', orderNumber: 'FW-ABC123', status: 'placed', deliveryMethod: 'courier', deliveryCost: 40,
  estimatedDays: 3, paymentMethod: 'upi', subtotal: 1000, taxAmount: 180, totalAmount: 1220,
  placedAt: '2026-10-13T06:00:00Z', updatedAt: '2026-10-13T06:00:00Z',
  customer: { id: 'c1', name: 'Asha Rao', email: 'asha@example.com', company: 'Kestrel Labs' },
  items: [{ id: 'i1', quantity: 1, unitPrice: 1000, totalPrice: 1000, fileName: 'gear.stl' }],
  quoteLineItems: [{ id: 'q1', statusActorId: 'staff-1' }],
};

vi.mock('@/hooks/useInternalData', () => ({
  useOrderDetailQuery: () => ({ data: order, isLoading: false, error: null, refetch: vi.fn() }),
  useInvalidateInternalData: () => vi.fn(),
}));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));

import InternalOrderDetail from '../InternalOrderDetail';

describe('Approve & Create Quote (#370)', () => {
  it('asks in a styled dialog with the order summary, not window.confirm', () => {
    const confirmSpy = vi.spyOn(window, 'confirm');
    render(
      <MemoryRouter initialEntries={['/dashboard/orders/o1']}>
        <Routes>
          <Route path="/dashboard/orders/:id" element={<InternalOrderDetail />} />
          <Route path="/dashboard/quote/new" element={<p>quote builder</p>} />
        </Routes>
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByRole('button', { name: /approve & create quote/i }));

    expect(confirmSpy).not.toHaveBeenCalled();
    const dialog = screen.getByRole('alertdialog');
    expect(dialog).toHaveTextContent('FW-ABC123');
    expect(dialog).toHaveTextContent('Asha Rao · Kestrel Labs');
    expect(dialog).toHaveTextContent('already has 1 staff-created quote');

    fireEvent.click(screen.getByRole('button', { name: /build another quote/i }));
    expect(screen.getByText('quote builder')).toBeInTheDocument();
  });
});
