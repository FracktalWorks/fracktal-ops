import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import InternalOrderDetail from '../InternalOrderDetail';
import * as useInternalDataModule from '@/hooks/useInternalData';

const mockOrder = {
  id: 'ord_123',
  orderNumber: 'ORD-2026-001',
  status: 'placed',
  deliveryMethod: 'standard',
  deliveryCost: 50,
  estimatedDays: 3,
  paymentMethod: 'card',
  subtotal: 1000,
  taxAmount: 180,
  totalAmount: 1230,
  placedAt: new Date().toISOString(),
  updatedAt: new Date().toISOString(),
  sentToProductionAt: null,
  reviewedByStaff: false,
  customer: {
    id: 'cust_1',
    name: 'Jane Doe',
    email: 'jane@example.com',
  },
  items: [
    {
      id: 'item_1',
      jobItemId: 'job_1',
      quantity: 1,
      unitPrice: 1000,
      totalPrice: 1000,
      jobItem: {
        file: { name: 'bracket.stl', url: 'https://example.com/bracket.stl' },
        material: { name: 'PLA' },
        color: 'Black',
      },
    },
  ],
  quoteLineItems: [],
};

const mockInvalidateOrder = vi.fn();
const mockInvalidateOrders = vi.fn();

vi.mock('@/hooks/useInternalData', () => ({
  useOrderDetailQuery: vi.fn(),
  useInvalidateInternalData: () => ({
    invalidateOrder: mockInvalidateOrder,
    invalidateOrders: mockInvalidateOrders,
  }),
}));

vi.mock('@/lib/api', () => ({
  getAuthHeaders: () => ({ Authorization: 'Bearer mock-token' }),
}));

vi.mock('@/components/parts/ModelThumbnail', () => ({
  ModelThumbnail: () => <div data-testid="model-thumbnail" />,
}));

vi.mock('@/components/quote/ModelViewer', () => ({
  ModelViewer: () => <div data-testid="model-viewer" />,
}));

describe('InternalOrderDetail — Issue #338', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: mockOrder,
      isLoading: false,
      error: null,
    } as any);

    window.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ success: true, message: 'Updated' }),
    } as any);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  const renderPage = (orderId = 'ord_123') => {
    return render(
      <MemoryRouter initialEntries={[`/dashboard/orders/${orderId}`]}>
        <Routes>
          <Route path="/dashboard/orders/:id" element={<InternalOrderDetail />} />
        </Routes>
      </MemoryRouter>
    );
  };

  it('does NOT render "Confirm Order" button or "Not yet reviewed" label when order is placed and unreviewed', () => {
    renderPage();

    // Redundant "Confirm Order" button must not exist
    expect(screen.queryByRole('button', { name: /confirm order/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/confirm order/i)).not.toBeInTheDocument();

    // Redundant "Not yet reviewed" warning label must not exist
    expect(screen.queryByText(/not yet reviewed/i)).not.toBeInTheDocument();

    // "Send to Production" button must be present
    expect(screen.getByRole('button', { name: /send to production/i })).toBeInTheDocument();

    // "Approve & Create Quote" button must be present
    expect(screen.getByRole('button', { name: /approve & create quote/i })).toBeInTheDocument();

    // Status dropdown must be present and contain "confirmed"
    const select = screen.getByRole('combobox') as HTMLSelectElement;
    expect(select).toBeInTheDocument();
    const options = Array.from(select.options).map((opt) => opt.value);
    expect(options).toContain('confirmed');
  });

  // #320: the server refuses "shipped" for a delivery order without one.
  it('asks for the tracking number before marking a delivery order shipped', async () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: { ...mockOrder, status: 'ready', deliveryMethod: 'standard', allowedNextStatuses: ['shipped', 'cancelled'] },
      isLoading: false,
      error: null,
      refetch: vi.fn(),
    } as any);
    renderPage();
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'shipped' } });
    expect(window.fetch).not.toHaveBeenCalled();

    fireEvent.change(screen.getByTestId('tracking-number'), { target: { value: 'DTDC123' } });
    fireEvent.click(screen.getByRole('button', { name: /mark shipped/i }));
    await waitFor(() => expect(window.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/api/customers/orders/ord_123/status'),
      expect.objectContaining({ body: JSON.stringify({ status: 'shipped', trackingNumber: 'DTDC123' }) }),
    ));
  });

  it('offers only the moves the server allows (#377)', () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: { ...mockOrder, reviewBeforePayment: true, allowedNextStatuses: ['pending_payment', 'paid', 'cancelled'] },
      isLoading: false,
      error: null,
    } as any);
    renderPage();
    const options = Array.from((screen.getByRole('combobox') as HTMLSelectElement).options).map((o) => o.value);
    expect(options).toEqual(['placed', 'pending_payment', 'paid', 'cancelled']);
  });

  it('shows why the customer rejected the quote (#376)', () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: { ...mockOrder, quoteRejection: { reasonLabel: 'Price too high', reason: 'cheaper locally', by: 'customer', at: null } },
      isLoading: false,
      error: null,
    } as any);
    renderPage();
    const banner = screen.getByTestId('quote-rejection');
    expect(banner).toHaveTextContent('Quote rejected by the customer: Price too high');
    expect(banner).toHaveTextContent('cheaper locally');
  });

  it('allows changing status to confirmed via the status dropdown', async () => {
    renderPage();

    const select = screen.getByRole('combobox') as HTMLSelectElement;
    fireEvent.change(select, { target: { value: 'confirmed' } });

    await waitFor(() => {
      expect(window.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/customers/orders/ord_123/status'),
        expect.objectContaining({
          method: 'PATCH',
          body: JSON.stringify({ status: 'confirmed' }),
        })
      );
    });

    expect(mockInvalidateOrder).toHaveBeenCalledWith('ord_123');
    expect(mockInvalidateOrders).toHaveBeenCalled();
  });

  // The portal is the handoff (2026-10-24): the factory needs each part's
  // file and the customer's orientation from this page.
  it('offers each part for download with the orientation to print it in', () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: { ...mockOrder, items: [{ ...mockOrder.items[0], rotationXDeg: 90, rotationYDeg: 0, rotationZDeg: 45 }] },
      isLoading: false,
      error: null,
    } as any);
    renderPage();
    expect(screen.getByTestId('download-item_1')).toHaveAttribute('href', 'https://example.com/bracket.stl');
    expect(screen.getByTestId('orientation-item_1')).toHaveTextContent('X 90°, then Y 0°, then Z 45°');
  });

  it('a sent order never reads "Waiting for payment" (FW-1A16767E387, 2026-10-26)', () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: {
        ...mockOrder, status: 'in_production', sentToProductionAt: '2026-10-26T04:34:35Z',
        productionBlockedReason: 'Order FW-1 was submitted for review: ...',
      },
      isLoading: false,
      error: null,
    } as any);
    renderPage();
    expect(screen.queryByTestId('awaiting-payment-note')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /sent to production/i })).toBeDisabled();
  });

  it('offers no Send to Production for an order already past it', () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: { ...mockOrder, status: 'shipped', sentToProductionAt: null },
      isLoading: false,
      error: null,
    } as any);
    renderPage();
    expect(screen.queryByRole('button', { name: /send to production/i })).not.toBeInTheDocument();
  });

  it('shows a sent order as sent, and does not send it again', () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: { ...mockOrder, status: 'in_production', sentToProductionAt: '2026-10-24T10:08:00Z' },
      isLoading: false,
      error: null,
    } as any);
    renderPage();
    const sent = screen.getByRole('button', { name: /sent to production/i });
    expect(sent).toBeDisabled();
    fireEvent.click(sent);
    expect(window.fetch).not.toHaveBeenCalled();
  });

  it('still renders "Send to Production" button and triggers production action', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);

    renderPage();

    const sendBtn = screen.getByRole('button', { name: /send to production/i });
    fireEvent.click(sendBtn);

    await waitFor(() => {
      expect(window.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/customers/orders/ord_123/send-to-production'),
        expect.objectContaining({
          method: 'POST',
        })
      );
    });
  });
});
