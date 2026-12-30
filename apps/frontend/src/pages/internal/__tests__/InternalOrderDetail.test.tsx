import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
const { toastMock } = vi.hoisted(() => ({ toastMock: vi.fn() }));
vi.mock('@/hooks/use-toast', () => ({ toast: toastMock }));
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react';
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
const mockInvalidateQuotes = vi.fn();

vi.mock('@/hooks/useInternalData', () => ({
  useOrderDetailQuery: vi.fn(),
  useInvalidateInternalData: () => ({
    invalidateOrder: mockInvalidateOrder,
    invalidateOrders: mockInvalidateOrders,
    invalidateQuotes: mockInvalidateQuotes,
  }),
}));

vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/api')>()),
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

  it('uses the order contact snapshot consistently across both cards when it differs from customer profile', () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: {
        ...mockOrder,
        billingName: 'Order Contact Name',
        billingCompany: 'Billing Company',
        contactEmail: 'order-contact@example.com',
        contactPhone: '+91 90000 00001',
        deliveryLine1: '42 Order Street',
        deliveryCity: 'Pune',
        deliveryState: 'Maharashtra',
        deliveryPincode: '411001',
        customer: {
          ...mockOrder.customer,
          name: 'Profile Name',
          company: 'Customer Company',
          email: 'profile@example.com',
          phone: '+91 99999 99999',
          address: '10 Profile Road',
          city: 'Delhi',
          state: 'Delhi',
          pincode: '110001',
        },
      },
      isLoading: false,
      error: null,
    } as any);

    renderPage();

    expect(screen.getAllByText('Order Contact Name')).toHaveLength(2);
    expect(screen.getAllByText('Billing Company')).toHaveLength(2);
    expect(screen.getAllByText('order-contact@example.com')).toHaveLength(2);
    expect(screen.getAllByText('+91 90000 00001')).toHaveLength(2);
    expect(screen.getByText('42 Order Street, Pune, Maharashtra, 411001')).toBeInTheDocument();

    expect(screen.queryByText('Profile Name')).not.toBeInTheDocument();
    expect(screen.queryByText('Customer Company')).not.toBeInTheDocument();
    expect(screen.queryByText('profile@example.com')).not.toBeInTheDocument();
    expect(screen.queryByText('+91 99999 99999')).not.toBeInTheDocument();
    expect(screen.queryByText(/10 Profile Road/)).not.toBeInTheDocument();
  });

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
    expect(banner).toHaveTextContent('Quote declined by the customer: Price too high');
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
    // A status change moves the order out of 'placed', which changes its
    // row in All Quotes (review stage, needs-quote filter): refresh it (#538).
    expect(mockInvalidateQuotes).toHaveBeenCalled();
  });

  it('refreshes All Quotes when a quote-rejected order is cancelled from the status menu (#538)', async () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: { ...mockOrder, reviewBeforePayment: true, reviewStage: 'quote_rejected', allowedNextStatuses: ['cancelled'] },
      isLoading: false,
      error: null,
    } as any);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderPage();

    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'cancelled' } });

    await waitFor(() => {
      expect(window.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/customers/orders/ord_123/status'),
        expect.objectContaining({ body: JSON.stringify({ status: 'cancelled' }) }),
      );
    });
    await waitFor(() => expect(mockInvalidateQuotes).toHaveBeenCalled());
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

  it('offers Record payment for an unpaid order stuck at Confirmed (#545)', () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: {
        ...mockOrder, status: 'confirmed', reviewStage: null, sentToProductionAt: null,
        productionBlockedReason: 'Order FW-1 is paid by card: it goes to production once the payment is confirmed.',
      },
      isLoading: false,
      error: null,
    } as any);
    renderPage();
    expect(screen.getByTestId('awaiting-payment-note')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Record payment' })).toBeInTheDocument();
    // Card: the gateway confirms it, so there is no "send unpaid" (#479).
    expect(screen.queryByTestId('send-unpaid-open')).not.toBeInTheDocument();
  });

  const unpaidBankTransfer = {
    ...mockOrder, status: 'placed', paymentMethod: 'bank_transfer', reviewStage: null, sentToProductionAt: null,
    totalAmount: 1770,
    productionBlockedReason:
      'Order FW-1 is paid by bank transfer and no payment is recorded yet: record the payment, or send it to production with a reason.',
    productionOverrideAllowed: true,
  };

  it('an unpaid bank transfer at Placed waits for payment, with Record payment and Send unpaid (#479)', () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: unpaidBankTransfer, isLoading: false, error: null,
    } as any);
    renderPage();
    expect(screen.getByTestId('awaiting-payment-note')).toHaveTextContent('send it unpaid with a reason');
    expect(screen.getByRole('button', { name: 'Record payment' })).toBeInTheDocument();
    expect(screen.getByTestId('send-unpaid-open')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^send to production$/i })).not.toBeInTheDocument();
  });

  it('sends an unpaid bank transfer with the reason typed (#479)', async () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: unpaidBankTransfer, isLoading: false, error: null,
    } as any);
    renderPage();
    fireEvent.click(screen.getByTestId('send-unpaid-open'));
    const submit = screen.getByTestId('send-unpaid-submit');
    fireEvent.change(screen.getByTestId('send-unpaid-reason'), { target: { value: 'too short' } });
    expect(submit).toBeDisabled(); // 10 characters, like the server
    fireEvent.change(screen.getByTestId('send-unpaid-reason'), {
      target: { value: '  Acme Ltd, net-30 terms agreed by Pavan ' },
    });
    fireEvent.click(submit);

    await waitFor(() => expect(mockInvalidateOrder).toHaveBeenCalledWith('ord_123'));
    expect(window.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/api/customers/orders/ord_123/send-to-production'),
      expect.objectContaining({
        method: 'POST', body: JSON.stringify({ overrideReason: 'Acme Ltd, net-30 terms agreed by Pavan' }),
      }),
    );
  });

  it('shows the server refusal in the Send unpaid dialog (#479)', async () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: unpaidBankTransfer, isLoading: false, error: null,
    } as any);
    window.fetch = vi.fn().mockResolvedValue({
      ok: false, status: 400, json: async () => ({ detail: 'Order FW-1 was submitted for review: ...' }),
    } as any);
    renderPage();
    fireEvent.click(screen.getByTestId('send-unpaid-open'));
    fireEvent.change(screen.getByTestId('send-unpaid-reason'), { target: { value: 'Acme Ltd, net-30 agreed' } });
    fireEvent.click(screen.getByTestId('send-unpaid-submit'));
    expect(await screen.findByRole('alert')).toHaveTextContent('submitted for review');
    expect(mockInvalidateOrder).not.toHaveBeenCalled();
  });

  it('shows who sent an order before payment and why, until it is paid (#479)', () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: {
        ...mockOrder, status: 'in_production', paymentMethod: 'pay_later', sentToProductionAt: '2026-12-12T09:00:00Z',
        paidAt: null, productionBlockedReason: null,
        productionOverride: { reason: 'Acme Ltd, net-30 terms agreed by Pavan', by: 'Ravi', at: '2026-12-12T09:00:00Z' },
      },
      isLoading: false,
      error: null,
    } as any);
    renderPage();
    const note = screen.getByTestId('production-override');
    expect(note).toHaveTextContent('Sent to production before payment');
    expect(note).toHaveTextContent('Acme Ltd, net-30 terms agreed by Pavan');
    expect(note).toHaveTextContent('Ravi');
    // The money arrives after the order moved on: it can still be recorded.
    fireEvent.click(screen.getByTestId('record-payment-after-override'));
    expect(screen.getByTestId('payment-reference')).toBeInTheDocument();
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

  it('says to cancel, and offers no Send or Approve, when every part is Cannot Print (#574)', () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: {
        ...mockOrder,
        status: 'placed',
        items: [{ ...mockOrder.items[0], cannotPrint: true, cannotPrintNote: 'Walls too thin' }],
      },
      isLoading: false,
      error: null,
    } as any);
    renderPage();
    expect(screen.getByTestId('all-cannot-print')).toHaveTextContent(/cancel the order/i);
    expect(screen.queryByRole('button', { name: /send quote to customer/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /mark accepted/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/ready to send to customer/i)).not.toBeInTheDocument();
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

  it.each([
    ['quality_check', 'standard', 'Quality Check ✓'],
    ['ready', 'standard', 'Ready to Ship ✓'],
    ['ready', 'pickup', 'Ready for Pickup ✓'],
    ['shipped', 'standard', 'Shipped ✓'],
    ['delivered', 'standard', 'Delivered ✓'],
    ['cancelled', 'standard', 'Cancelled'],
    ['refunded', 'standard', 'Refunded'],
    // Stages with no label of their own keep the plain sent label.
    ['in_production', 'standard', 'Sent to Production ✓'],
    ['paid', 'standard', 'Sent to Production ✓'],
    ['confirmed', 'pickup', 'Sent to Production ✓'],
  ])(
    'updates the sent button label to match the current stage (%s / %s -> %s)',
    (status, deliveryMethod, expectedLabel) => {
      vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
        data: { ...mockOrder, status, deliveryMethod, sentToProductionAt: '2026-10-24T10:08:00Z' },
        isLoading: false,
        error: null,
      } as any);
      renderPage();
      const pill = screen.getByRole('button', { name: expectedLabel });
      expect(pill).toBeDisabled();
      cleanup();
    }
  );

  it('colours a sent-then-refunded order as an exception, not a success', () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: { ...mockOrder, status: 'refunded', sentToProductionAt: '2026-10-24T10:08:00Z' },
      isLoading: false,
      error: null,
    } as any);
    renderPage();
    const pill = screen.getByRole('button', { name: 'Refunded' });
    expect(pill.className).toContain('!bg-destructive/80');
    expect(pill.className).not.toContain('!bg-emerald-600');
  });

  it.each(['shipped', 'delivered', 'cancelled', 'refunded'])(
    'shows no stage pill for a %s order that was never sent to production',
    (status) => {
      vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
        data: { ...mockOrder, status, sentToProductionAt: null },
        isLoading: false,
        error: null,
      } as any);
      renderPage();
      for (const label of [
        'Sent to Production ✓', 'Quality Check ✓', 'Ready to Ship ✓', 'Ready for Pickup ✓',
        'Shipped ✓', 'Delivered ✓', 'Cancelled', 'Refunded', 'Send to Production',
      ]) {
        expect(screen.queryByRole('button', { name: label })).not.toBeInTheDocument();
      }
      cleanup();
    }
  );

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

  it('prompts confirmation when selecting cancelled from the status dropdown', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(false);
    renderPage();

    const select = screen.getByRole('combobox');
    fireEvent.change(select, { target: { value: 'cancelled' } });

    expect(confirmSpy).toHaveBeenCalledWith(expect.stringContaining('cancel order ORD-2026-001'));
    expect(window.fetch).not.toHaveBeenCalledWith(
      expect.stringContaining('/status'),
      expect.objectContaining({ method: 'PATCH' }),
    );
  });

  it('allows internal team to price an unpriced item after review', async () => {
    const unpricedOrder = {
      ...mockOrder,
      items: [
        {
          id: 'item_unpriced',
          jobItemId: 'job_2',
          quantity: 2,
          unitPrice: 0,
          totalPrice: 0,
          fileName: 'bracket_unpriced.stl',
          reviewReason: "Couldn't be priced automatically: slicing it takes too long with these settings",
        },
      ],
    };

    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: unpricedOrder,
      isLoading: false,
      error: null,
    } as any);

    renderPage();

    // Verify unpriced status is indicated
    expect(screen.getByText(/needs a quote/i)).toBeInTheDocument();

    // Click "Price Part" button
    const priceBtn = screen.getByTestId('price-item-btn-item_unpriced');
    expect(priceBtn).toBeInTheDocument();
    fireEvent.click(priceBtn);

    // Modal opens
    expect(screen.getByTestId('unit-price-input')).toBeInTheDocument();
    expect(screen.getByTestId('save-price-btn')).toBeInTheDocument();

    // Type unit price 450
    fireEvent.change(screen.getByTestId('unit-price-input'), { target: { value: '450' } });

    // Click save
    fireEvent.click(screen.getByTestId('save-price-btn'));

    await waitFor(() => {
      expect(window.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/customers/orders/ord_123/items/item_unpriced'),
        expect.objectContaining({
          method: 'PATCH',
          body: JSON.stringify({
            unitPrice: 450,
            cannotPrint: false,
          }),
        })
      );
      expect(mockInvalidateOrder).toHaveBeenCalledWith('ord_123');
      expect(mockInvalidateOrders).toHaveBeenCalled();
    });
  });

  it('allows internal team to mark a part as cannot print with a mandatory description note', async () => {
    const reviewOrder = {
      ...mockOrder,
      items: [
        {
          id: 'item_complex',
          quantity: 1,
          unitPrice: 0,
          totalPrice: 0,
          fileName: 'complex_lattice.stl',
          reviewReason: 'Slow slice incident',
        },
      ],
    };

    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: reviewOrder,
      isLoading: false,
      error: null,
    } as any);

    renderPage();

    // Click "Cannot Print" button
    const cannotPrintBtn = screen.getByTestId('cannot-print-btn-item_complex');
    expect(cannotPrintBtn).toBeInTheDocument();
    fireEvent.click(cannotPrintBtn);

    // Dialog opens
    const noteInput = screen.getByTestId('cannot-print-note-input');
    const confirmBtn = screen.getByTestId('confirm-cannot-print-btn');
    expect(noteInput).toBeInTheDocument();

    // Confirm button is disabled when note is empty
    expect(confirmBtn).toBeDisabled();

    // Enter note explaining why it cannot be printed
    fireEvent.change(noteInput, {
      target: {
        value: 'Mesh contains severe self-intersections and walls thinner than 0.8mm which cannot be resolved.',
      },
    });
    expect(confirmBtn).not.toBeDisabled();

    // Click Confirm Cannot Print
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(window.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/customers/orders/ord_123/items/item_complex'),
        expect.objectContaining({
          method: 'PATCH',
          body: JSON.stringify({
            cannotPrint: true,
            note: 'Mesh contains severe self-intersections and walls thinner than 0.8mm which cannot be resolved.',
          }),
        })
      );
      expect(mockInvalidateOrder).toHaveBeenCalledWith('ord_123');
      expect(mockInvalidateOrders).toHaveBeenCalled();
    });
  });

  it('displays the unprintable badge and engineering note when a part cannot be printed', () => {
    const unprintableOrder = {
      ...mockOrder,
      items: [
        {
          id: 'item_unprintable',
          quantity: 1,
          unitPrice: 0,
          totalPrice: 0,
          fileName: 'broken_part.stl',
          cannotPrint: true,
          reviewReason: 'Cannot be printed: Wall thickness at the base is only 0.4mm',
          operatorNotes: 'Wall thickness at the base is only 0.4mm',
        },
      ],
    };

    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: unprintableOrder,
      isLoading: false,
      error: null,
    } as any);

    renderPage();

    expect(screen.getByTestId('unprintable-badge-item_unprintable')).toHaveTextContent(/cannot be printed/i);
    expect(screen.getByTestId('cannot-print-note-item_unprintable')).toHaveTextContent(/Wall thickness at the base is only 0.4mm/i);
    expect(screen.getByTestId('cannot-print-btn-item_unprintable')).toHaveTextContent(/edit note/i);

    // Issue 7: Unprintable part is NOT counted in unpriced items!
    expect(screen.queryByTestId('unpriced-parts-note')).not.toBeInTheDocument();
    // #574: with every part Cannot Print there is nothing to quote (the server
    // refuses to send a Rs 0 quote), so the page says to cancel instead of
    // offering Send.
    expect(screen.getByTestId('all-cannot-print')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Send Quote to Customer/i })).not.toBeInTheDocument();
  });

  it('correctly distinguishes unpriced printable parts from unprintable parts in summary', () => {
    const mixedOrder = {
      ...mockOrder,
      items: [
        {
          id: 'item_1',
          quantity: 1,
          unitPrice: 500,
          totalPrice: 500,
          fileName: 'valid_part.stl',
          reviewReason: null,
        },
        {
          id: 'item_2',
          quantity: 1,
          unitPrice: 0,
          totalPrice: 0,
          fileName: 'broken_part.stl',
          cannotPrint: true,
          reviewReason: 'Cannot be printed: Shell is non-manifold',
        },
        {
          id: 'item_3',
          quantity: 1,
          unitPrice: 0,
          totalPrice: 0,
          fileName: 'waiting_part.stl',
          reviewReason: null,
        },
      ],
    };

    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: mixedOrder,
      isLoading: false,
      error: null,
    } as any);

    renderPage();

    // 1 part is unpriced (item_3), 1 is cannot print (item_2), 1 is priced (item_1)
    const unpricedNote = screen.getByTestId('unpriced-parts-note');
    expect(unpricedNote).toHaveTextContent(
      '1 of 2 printable parts priced. waiting_part.stl needs a price in the quote and is not in the total below.'
    );

    const unprintableNote = screen.getByTestId('unprintable-parts-note');
    expect(unprintableNote).toHaveTextContent(
      '1 part marked as cannot print (excluded from total).'
    );

    expect(screen.getByText(/1 unpriced part\(s\) remaining\. Price all parts to send the quote\./i)).toBeInTheDocument();
  });

  it('renders payment reconciliation banner when late capture or amount mismatch requires manual refund', () => {
    const flaggedOrder = {
      ...mockOrder,
      paymentReconciliation: [
        {
          id: 'log_1',
          reason: 'late_capture_amount_mismatch',
          paymentId: 'pay_old_1',
          intentId: 'rzp_old_1',
          gateway: 'razorpay',
          amountPaise: 100000,
          expectedOrderTotalPaise: 200000,
          refundRequired: true,
          instructions: 'Issue a manual refund in razorpay or reconcile with the customer.',
        },
      ],
    };

    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: flaggedOrder,
      isLoading: false,
      error: null,
    } as any);

    renderPage();

    const banner = screen.getByTestId('payment-reconciliation');
    expect(banner).toHaveTextContent(/Payment Reconciliation \/ Manual Refund Required/i);
    expect(banner).toHaveTextContent(/late capture amount mismatch/i);
    expect(banner).toHaveTextContent(/Issue a manual refund in razorpay/i);
    expect(banner).toHaveTextContent(/pay_old_1/);
    // The amounts are paise (#556): 100000 paise is Rs 1,000, not Rs 10.
    expect(banner).toHaveTextContent('Captured ₹1,000.00');
    expect(banner).toHaveTextContent('vs Expected ₹2,000.00');
  });

  const flag = (over: Record<string, unknown> = {}) => ({
    id: 'log_1',
    reason: 'late_capture_after_recall',
    paymentId: 'pay_1',
    gateway: 'razorpay',
    amountPaise: 181000,
    refundRequired: true,
    instructions: 'Refund it in razorpay.',
    resolvedAt: null,
    resolvedBy: null,
    resolutionNote: null,
    ...over,
  });

  it('marks a reconciliation flag resolved with a note (#550)', async () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: { ...mockOrder, paymentReconciliation: [flag()] },
      isLoading: false,
      error: null,
    } as any);
    renderPage();

    fireEvent.click(screen.getByTestId('resolve-reconciliation-log_1'));
    const submit = screen.getByTestId('resolve-reconciliation-submit');
    expect(submit).toBeDisabled(); // a note is required
    fireEvent.change(screen.getByTestId('resolve-reconciliation-note'), {
      target: { value: '  Refunded ₹1,810 in Razorpay, rfnd_9  ' },
    });
    fireEvent.click(submit);

    await waitFor(() => expect(mockInvalidateOrder).toHaveBeenCalledWith('ord_123'));
    expect(window.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/api/customers/orders/ord_123/payment-reconciliation/log_1/resolve'),
      expect.objectContaining({ method: 'POST', body: JSON.stringify({ note: 'Refunded ₹1,810 in Razorpay, rfnd_9' }) }),
    );
  });

  it('shows the server error and keeps the dialog open when resolving fails', async () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: { ...mockOrder, paymentReconciliation: [flag()] },
      isLoading: false,
      error: null,
    } as any);
    window.fetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 409,
      json: async () => ({ detail: 'This payment issue is already marked resolved.' }),
    } as any);
    renderPage();

    fireEvent.click(screen.getByTestId('resolve-reconciliation-log_1'));
    fireEvent.change(screen.getByTestId('resolve-reconciliation-note'), { target: { value: 'refunded' } });
    fireEvent.click(screen.getByTestId('resolve-reconciliation-submit'));

    expect(await screen.findByRole('alert')).toHaveTextContent('already marked resolved');
    expect(mockInvalidateOrder).not.toHaveBeenCalled();
  });

  it('moves a resolved flag out of the red banner into the resolved list (#550)', () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: {
        ...mockOrder,
        paymentReconciliation: [
          flag({ id: 'log_open', paymentId: 'pay_open' }),
          flag({
            id: 'log_done', paymentId: 'pay_done', resolvedAt: '2026-12-12T09:30:00Z',
            resolvedBy: 'Ravi', resolutionNote: 'Refunded in Razorpay, rfnd_9',
          }),
        ],
      },
      isLoading: false,
      error: null,
    } as any);
    renderPage();

    const banner = screen.getByTestId('payment-reconciliation');
    expect(banner).toHaveTextContent('pay_open');
    expect(banner).not.toHaveTextContent('pay_done');
    expect(screen.queryByTestId('resolve-reconciliation-log_done')).not.toBeInTheDocument();

    const resolved = screen.getByTestId('payment-reconciliation-resolved');
    expect(resolved).toHaveTextContent('Refunded in Razorpay, rfnd_9');
    expect(resolved).toHaveTextContent('Resolved by Ravi');
  });

  it('shows no red banner once every flag is resolved', () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: {
        ...mockOrder,
        paymentReconciliation: [flag({ resolvedAt: '2026-12-12T09:30:00Z', resolvedBy: 'Ravi', resolutionNote: 'done' })],
      },
      isLoading: false,
      error: null,
    } as any);
    renderPage();

    expect(screen.queryByTestId('payment-reconciliation')).not.toBeInTheDocument();
    expect(screen.getByTestId('payment-reconciliation-resolved')).toBeInTheDocument();
  });
});

describe('InternalOrderDetail — quotes cache invalidation (#538)', () => {
  const quoteReadyOrder = {
    ...mockOrder,
    reviewBeforePayment: true,
    reviewStage: 'needs_quote',
    items: [
      {
        id: 'item_1',
        quantity: 1,
        unitPrice: 500,
        totalPrice: 500,
        fileName: 'bracket.stl',
        reviewReason: null,
      },
    ],
  };

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: quoteReadyOrder,
      isLoading: false,
      error: null,
    } as any);
    window.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ success: true }),
    } as any);
    vi.spyOn(window, 'alert').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  const renderPage = () =>
    render(
      <MemoryRouter initialEntries={['/dashboard/orders/ord_123']}>
        <Routes>
          <Route path="/dashboard/orders/:id" element={<InternalOrderDetail />} />
        </Routes>
      </MemoryRouter>
    );

  it('invalidates quotes, order, and orders caches after sending a quote', async () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /Send Quote to Customer/i }));

    await waitFor(() => {
      expect(window.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/customers/orders/ord_123/send-quote'),
        expect.objectContaining({ method: 'POST' })
      );
      expect(mockInvalidateOrder).toHaveBeenCalledWith('ord_123');
      expect(mockInvalidateOrders).toHaveBeenCalledTimes(1);
      expect(mockInvalidateQuotes).toHaveBeenCalledTimes(1);
    });
  });

  it('invalidates quotes, order, and orders caches after direct quote approval', async () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /mark accepted \(customer agreed\)/i }));

    fireEvent.change(screen.getByTestId('agreed-via'), { target: { value: 'phone' } });
    fireEvent.click(screen.getByTestId('confirm-agreed'));

    await waitFor(() => {
      expect(window.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/customers/orders/ord_123/approve-quote'),
        expect.objectContaining({ method: 'POST' })
      );
      expect(mockInvalidateOrder).toHaveBeenCalledWith('ord_123');
      expect(mockInvalidateOrders).toHaveBeenCalledTimes(1);
      expect(mockInvalidateQuotes).toHaveBeenCalledTimes(1);
    });
  });

  it('invalidates quotes, order, and orders caches after recalling a quote', async () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: { ...quoteReadyOrder, reviewStage: 'quote_sent' },
      isLoading: false,
      error: null,
    } as any);
    vi.spyOn(window, 'confirm').mockReturnValue(true);

    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /Recall Quote/i }));

    await waitFor(() => {
      expect(window.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/customers/orders/ord_123/recall-quote'),
        expect.objectContaining({ method: 'POST' })
      );
      expect(mockInvalidateOrder).toHaveBeenCalledWith('ord_123');
      expect(mockInvalidateOrders).toHaveBeenCalledTimes(1);
      expect(mockInvalidateQuotes).toHaveBeenCalledTimes(1);
    });
  });

  // #577: an accepted-but-unpaid review order (abandoned checkout) can be
  // recalled from the page; before, only the API could do it.
  it('offers Recall for an accepted, unpaid review order and shows why the server refuses', async () => {
    for (const status of ['quote_approved', 'pending_payment']) {
      vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
        data: { ...quoteReadyOrder, status, reviewBeforePayment: true, reviewStage: null, paidAt: null, sentToProductionAt: null },
        isLoading: false,
        error: null,
      } as any);
      vi.spyOn(window, 'confirm').mockReturnValue(true);
      toastMock.mockClear(); // each status is checked on its own
      window.fetch = vi.fn().mockResolvedValue({
        ok: false,
        status: 409,
        json: async () => ({ detail: 'Cannot recall quote for order FW-1: a payment is currently pending or checkout is in flight.' }),
      }) as any;

      renderPage();
      expect(screen.getByTestId('quote-accepted-awaiting-payment')).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: /Recall Quote to Revise/i }));

      await waitFor(() => {
        expect(window.fetch).toHaveBeenCalledWith(
          expect.stringContaining('/api/customers/orders/ord_123/recall-quote'),
          expect.objectContaining({ method: 'POST' })
        );
        expect(toastMock).toHaveBeenCalledWith(expect.objectContaining({ description: expect.stringContaining('checkout is in flight'), variant: 'destructive' }));
      });
      cleanup();
    }
  });

  it('offers no Recall for an accepted order once it is paid (#577)', () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: { ...quoteReadyOrder, status: 'pending_payment', reviewBeforePayment: true, reviewStage: null, paidAt: '2026-12-09T06:00:00Z' },
      isLoading: false,
      error: null,
    } as any);
    renderPage();
    expect(screen.queryByTestId('quote-accepted-awaiting-payment')).not.toBeInTheDocument();
  });

  it('offers no Recall for an order that never went through review (#577)', () => {
    // A Quote Builder order the customer accepted has no review loop to go back to.
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: { ...quoteReadyOrder, status: 'pending_payment', reviewBeforePayment: false, reviewStage: null, paidAt: null },
      isLoading: false,
      error: null,
    } as any);
    renderPage();
    expect(screen.queryByTestId('quote-accepted-awaiting-payment')).not.toBeInTheDocument();
  });

  it('does not invalidate quotes or order caches when a quote action fails', async () => {
    window.fetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 500,
      json: async () => ({ detail: 'Server error' }),
    } as any);

    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /Send Quote to Customer/i }));

    await waitFor(() => {
      expect(toastMock).toHaveBeenCalledWith(expect.objectContaining({ description: 'Server error', variant: 'destructive' }));
    });
    expect(mockInvalidateQuotes).not.toHaveBeenCalled();
    expect(mockInvalidateOrder).not.toHaveBeenCalled();
    expect(mockInvalidateOrders).not.toHaveBeenCalled();
  });

  it('does not call recall API or invalidate quotes when recall confirmation is cancelled', () => {
    vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
      data: { ...quoteReadyOrder, reviewStage: 'quote_sent' },
      isLoading: false,
      error: null,
    } as any);
    vi.spyOn(window, 'confirm').mockReturnValue(false);

    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /Recall Quote/i }));

    expect(window.fetch).not.toHaveBeenCalled();
    expect(mockInvalidateQuotes).not.toHaveBeenCalled();
    expect(mockInvalidateOrder).not.toHaveBeenCalled();
    expect(mockInvalidateOrders).not.toHaveBeenCalled();
  });
});
