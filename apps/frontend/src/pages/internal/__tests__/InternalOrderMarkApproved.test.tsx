import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

let currentOrder: any = null;

vi.mock('@/hooks/useInternalData', () => ({
  useOrderDetailQuery: () => ({ data: currentOrder, isLoading: false, error: null, refetch: vi.fn() }),
  useInvalidateInternalData: () => ({ invalidateOrder: vi.fn(), invalidateOrders: vi.fn(), invalidateQuotes: vi.fn() }),
}));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));

import InternalOrderDetail from '../InternalOrderDetail';

describe('InternalOrderDetail — Quote Approval & ₹0 Guards', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('hides Mark Approved when all items are unprintable and order subtotal is ₹0', () => {
    currentOrder = {
      id: 'o_unprintable',
      orderNumber: 'FW-ZERO1',
      status: 'placed',
      subtotal: 0,
      totalAmount: 0,
      customer: { id: 'c1', name: 'Test Customer', email: 'cust@example.com' },
      items: [
        {
          id: 'i1',
          fileName: 'broken.stl',
          quantity: 1,
          unitPrice: 0,
          totalPrice: 0,
          cannotPrint: true,
          reviewReason: 'Cannot be printed: Wall thickness 0.3mm too thin',
        },
      ],
      quoteLineItems: [],
    };

    render(
      <MemoryRouter initialEntries={['/dashboard/orders/o_unprintable']}>
        <Routes>
          <Route path="/dashboard/orders/:id" element={<InternalOrderDetail />} />
        </Routes>
      </MemoryRouter>,
    );

    const markApprovedBtn = screen.getByRole('button', { name: /mark approved \(customer agreed\)/i });
    expect(markApprovedBtn).toBeDisabled();
    expect(markApprovedBtn).toHaveAttribute('title', expect.stringContaining('Cannot approve an order with ₹0 subtotal'));
  });

  it('hides Mark Approved when printable parts are unpriced', () => {
    currentOrder = {
      id: 'o_unpriced',
      orderNumber: 'FW-ZERO2',
      status: 'placed',
      subtotal: 0,
      totalAmount: 0,
      customer: { id: 'c1', name: 'Test Customer', email: 'cust@example.com' },
      items: [
        {
          id: 'i1',
          fileName: 'bracket.stl',
          quantity: 1,
          unitPrice: 0,
          totalPrice: 0,
          reviewReason: null,
        },
      ],
      quoteLineItems: [],
    };

    render(
      <MemoryRouter initialEntries={['/dashboard/orders/o_unpriced']}>
        <Routes>
          <Route path="/dashboard/orders/:id" element={<InternalOrderDetail />} />
        </Routes>
      </MemoryRouter>,
    );

    expect(screen.getByText(/1 unpriced part\(s\) remaining/i)).toBeInTheDocument();
    expect(screen.queryByText(/mark approved \(customer agreed\)/i)).not.toBeInTheDocument();
  });

  it('renders and enables Mark Approved when printable parts are priced > ₹0', () => {
    currentOrder = {
      id: 'o_priced',
      orderNumber: 'FW-PRICED1',
      status: 'placed',
      subtotal: 500,
      totalAmount: 590,
      customer: { id: 'c1', name: 'Test Customer', email: 'cust@example.com' },
      items: [
        {
          id: 'i1',
          fileName: 'bracket.stl',
          quantity: 1,
          unitPrice: 500,
          totalPrice: 500,
          reviewReason: null,
        },
      ],
      quoteLineItems: [],
    };

    render(
      <MemoryRouter initialEntries={['/dashboard/orders/o_priced']}>
        <Routes>
          <Route path="/dashboard/orders/:id" element={<InternalOrderDetail />} />
        </Routes>
      </MemoryRouter>,
    );

    const approveBtn = screen.getByRole('button', { name: /mark approved \(customer agreed\)/i });
    expect(approveBtn).toBeInTheDocument();
    expect(approveBtn).not.toBeDisabled();

    const sendBtn = screen.getByRole('button', { name: /send quote to customer/i });
    expect(sendBtn).toBeInTheDocument();
    expect(sendBtn).not.toBeDisabled();
  });

  it('disables Mark Approved in quote_sent stage if order has ₹0 subtotal', () => {
    currentOrder = {
      id: 'o_sent_zero',
      orderNumber: 'FW-ZERO3',
      status: 'placed',
      reviewStage: 'quote_sent',
      subtotal: 0,
      totalAmount: 0,
      customer: { id: 'c1', name: 'Test Customer', email: 'cust@example.com' },
      items: [
        {
          id: 'i1',
          fileName: 'casing.stl',
          quantity: 1,
          unitPrice: 0,
          totalPrice: 0,
          cannotPrint: true,
          reviewReason: 'Cannot be printed',
        },
      ],
      quoteLineItems: [],
    };

    render(
      <MemoryRouter initialEntries={['/dashboard/orders/o_sent_zero']}>
        <Routes>
          <Route path="/dashboard/orders/:id" element={<InternalOrderDetail />} />
        </Routes>
      </MemoryRouter>,
    );

    const approveBtn = screen.getByRole('button', { name: /mark approved \(customer agreed\)/i });
    expect(approveBtn).toBeInTheDocument();
    expect(approveBtn).toBeDisabled();
  });
});

