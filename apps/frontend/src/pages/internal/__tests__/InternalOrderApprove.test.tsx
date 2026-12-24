import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
const { toastMock } = vi.hoisted(() => ({ toastMock: vi.fn() }));
vi.mock('@/hooks/use-toast', () => ({ toast: toastMock }));
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const mockInvalidateOrder = vi.fn();
const mockInvalidateOrders = vi.fn();
let currentOrder: any = {
  id: 'o1', orderNumber: 'FW-ABC123', status: 'placed', deliveryMethod: 'courier', deliveryCost: 40,
  estimatedDays: 3, paymentMethod: 'upi', subtotal: 1000, taxAmount: 180, totalAmount: 1220,
  placedAt: '2026-10-13T06:00:00Z', updatedAt: '2026-10-13T06:00:00Z',
  reviewBeforePayment: true, reviewStage: 'needs_quote',
  customer: { id: 'c1', name: 'Asha Rao', email: 'asha@example.com', company: 'Kestrel Labs' },
  items: [{ id: 'i1', quantity: 1, unitPrice: 1000, totalPrice: 1000, fileName: 'gear.stl' }],
  quoteLineItems: [{ id: 'q1', statusActorId: 'staff-1' }],
};

vi.mock('@/hooks/useInternalData', () => ({
  useOrderDetailQuery: () => ({ data: currentOrder, isLoading: false, error: null }),
  useInvalidateInternalData: () => ({ invalidateOrder: mockInvalidateOrder, invalidateOrders: mockInvalidateOrders, invalidateQuotes: vi.fn() }),
}));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));

import InternalOrderDetail from '../InternalOrderDetail';

describe('Approve & Create Quote (#370) and Mark accepted (#487)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    currentOrder = {
      id: 'o1', orderNumber: 'FW-ABC123', status: 'placed', deliveryMethod: 'courier', deliveryCost: 40,
      estimatedDays: 3, paymentMethod: 'upi', subtotal: 1000, taxAmount: 180, totalAmount: 1220,
      placedAt: '2026-10-13T06:00:00Z', updatedAt: '2026-10-13T06:00:00Z',
      reviewBeforePayment: true, reviewStage: 'needs_quote',
      customer: { id: 'c1', name: 'Asha Rao', email: 'asha@example.com', company: 'Kestrel Labs' },
      items: [{ id: 'i1', quantity: 1, unitPrice: 1000, totalPrice: 1000, fileName: 'gear.stl' }],
      quoteLineItems: [{ id: 'q1', statusActorId: 'staff-1' }],
    };
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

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

  it('allows staff to Mark accepted (Customer Agreed) before a quote is sent and refetches on success', async () => {
    currentOrder = { ...currentOrder, quoteLineItems: [] };
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
      ok: true,
      json: async () => ({ success: true, status: 'quote_approved' }),
    } as Response);

    render(
      <MemoryRouter initialEntries={['/dashboard/orders/o1']}>
        <Routes>
          <Route path="/dashboard/orders/:id" element={<InternalOrderDetail />} />
        </Routes>
      </MemoryRouter>,
    );

    const markApprovedBtn = screen.getByRole('button', { name: /mark accepted \(customer agreed\)/i });
    expect(markApprovedBtn).toBeEnabled();
    fireEvent.click(markApprovedBtn);

    // Staff must say how the customer agreed before anything is sent (#487).
    const confirm = screen.getByTestId('confirm-agreed');
    expect(confirm).toBeDisabled();
    expect(fetchSpy).not.toHaveBeenCalled();
    fireEvent.change(screen.getByTestId('agreed-via'), { target: { value: 'phone' } });
    fireEvent.change(screen.getByTestId('agreed-note'), { target: { value: 'Call with buyer' } });
    fireEvent.click(confirm);

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining('/api/customers/orders/o1/approve-quote'),
        expect.objectContaining({ method: 'POST', body: JSON.stringify({ agreedVia: 'phone', note: 'Call with buyer' }) }),
      );
    });
    await waitFor(() => expect(mockInvalidateOrder).toHaveBeenCalledWith('o1'));
    expect(mockInvalidateOrders).toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByTestId('confirm-agreed')).not.toBeInTheDocument());
  });

  it('"Other" needs a note before staff can confirm', () => {
    currentOrder = { ...currentOrder, quoteLineItems: [] };
    render(
      <MemoryRouter initialEntries={['/dashboard/orders/o1']}>
        <Routes>
          <Route path="/dashboard/orders/:id" element={<InternalOrderDetail />} />
        </Routes>
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole('button', { name: /mark accepted \(customer agreed\)/i }));
    fireEvent.change(screen.getByTestId('agreed-via'), { target: { value: 'other' } });
    expect(screen.getByTestId('confirm-agreed')).toBeDisabled();
    fireEvent.change(screen.getByTestId('agreed-note'), { target: { value: 'Agreed at the trade show' } });
    expect(screen.getByTestId('confirm-agreed')).toBeEnabled();
  });

  it('shows server error alert and re-enables Mark accepted button when approval fails', async () => {
    currentOrder = { ...currentOrder, quoteLineItems: [] };
    toastMock.mockClear();
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
      ok: false,
      status: 400,
      json: async () => ({ detail: 'Order has 1 unpriced printable part(s).' }),
    } as Response);

    render(
      <MemoryRouter initialEntries={['/dashboard/orders/o1']}>
        <Routes>
          <Route path="/dashboard/orders/:id" element={<InternalOrderDetail />} />
        </Routes>
      </MemoryRouter>,
    );

    const markApprovedBtn = screen.getByRole('button', { name: /mark accepted \(customer agreed\)/i });
    fireEvent.click(markApprovedBtn);
    fireEvent.change(screen.getByTestId('agreed-via'), { target: { value: 'email' } });
    fireEvent.click(screen.getByTestId('confirm-agreed'));

    await waitFor(() => {
      expect(toastMock).toHaveBeenCalledWith(expect.objectContaining({ description: 'Order has 1 unpriced printable part(s).', variant: 'destructive' }));
    });
    expect(markApprovedBtn).toBeEnabled();
    expect(screen.getByTestId('confirm-agreed')).toBeInTheDocument();
  });
});
