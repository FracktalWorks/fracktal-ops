import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within, fireEvent, act } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import InternalQuoteDetail from '../InternalQuoteDetail';
import * as useInternalDataModule from '@/hooks/useInternalData';
import { sendQuote, sendQuoteGroup } from '@/lib/api';

// Metorite 1559: a 3-part quote made with New quote showed one part, Order "-",
// Material "-" and "- layers". A New-quote quote has no order page, so its
// other parts could not be seen together anywhere.

vi.mock('@/hooks/useInternalData', () => ({
  useQuoteDetailQuery: vi.fn(),
  useQuoteGroupQuery: vi.fn(),
  useInvalidateInternalData: () => ({ invalidateQuote: vi.fn(), invalidateQuotes: vi.fn(), invalidateOrder: vi.fn(), invalidateOrders: vi.fn() }),
}));

vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/api')>()),
  sendQuote: vi.fn(),
  sendQuoteGroup: vi.fn(),
}));

const GROUP = 'g-1';
const line = (id: string, fileName: string, extra: Record<string, unknown> = {}) => ({
  id, quoteGroupId: GROUP, fileName, status: 'sent', quantity: 1, calculatedPrice: 100,
  material: { name: 'PLA' }, ...extra,
});
const current = {
  ...line('ql-2', 'bracket.stl', { quantity: 2, calculatedPrice: 250.5 }),
  customer: { name: 'Asha', email: 'asha@example.com' },
  order: null,
  taxAmount: 90.18,
  shippingPrice: 0,
  createdAt: new Date().toISOString(),
  statusUpdatedAt: null,
  process: null,
  machine: null,
  supportType: 'none',
};
// Totals the server computed; deliberately not what the rows would add up to,
// so the page can only show them by reading them.
const group = {
  id: GROUP,
  items: [line('ql-1', 'gear.stl'), current, line('ql-3', 'cover.stl', { material: null, calculatedPrice: 40, quantity: 3 })],
  partsSubtotal: 721.0,
  customLineItems: [{ id: 'c1', description: 'Sanding', quantity: 1, totalPrice: 150 }],
  discountPercent: 10,
  discountReason: 'Repeat customer',
  discountAmount: 87.1,
  taxAmount: 141.11,
  shippingPrice: 95,
  shippingIfDelivered: true,
  total: 1020.01,
};

function renderWith(item: Record<string, unknown>, groupData: unknown) {
  vi.mocked(useInternalDataModule.useQuoteDetailQuery).mockReturnValue({
    data: item, isLoading: false, error: null,
  } as unknown as ReturnType<typeof useInternalDataModule.useQuoteDetailQuery>);
  vi.mocked(useInternalDataModule.useQuoteGroupQuery).mockReturnValue({
    data: groupData,
  } as unknown as ReturnType<typeof useInternalDataModule.useQuoteGroupQuery>);
  render(
    <MemoryRouter initialEntries={['/dashboard/quote/ql-2']}>
      <Routes>
        <Route path="/dashboard/quote/:id" element={<InternalQuoteDetail />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('InternalQuoteDetail: every part of a quote (Metorite 1559)', () => {
  beforeEach(() => vi.mocked(useInternalDataModule.useQuoteGroupQuery).mockReset());

  it("lists every part of the quote, links each one, and shows the server's totals", () => {
    renderWith(current, group);

    expect(useInternalDataModule.useQuoteGroupQuery).toHaveBeenCalledWith(GROUP);
    const section = screen.getByTestId('quote-group-parts');
    expect(within(section).getByText('Parts in this quote (3)')).toBeInTheDocument();

    const rows = within(section).getAllByTestId('quote-group-part');
    expect(rows).toHaveLength(3);
    expect(within(rows[0]).getByRole('link', { name: 'gear.stl' })).toHaveAttribute('href', '/dashboard/quote/ql-1');
    expect(within(rows[1]).getByRole('link', { name: 'bracket.stl' })).toHaveAttribute('href', '/dashboard/quote/ql-2');
    expect(within(rows[2]).getByRole('link', { name: 'cover.stl' })).toHaveAttribute('href', '/dashboard/quote/ql-3');

    // The current part is marked.
    expect(rows[1]).toHaveAttribute('aria-current', 'page');
    expect(within(rows[1]).getByText('(this part)')).toBeInTheDocument();
    expect(rows[0]).not.toHaveAttribute('aria-current');

    // Material, quantity, unit price, line total, status.
    expect(rows[1]).toHaveTextContent('PLA');
    expect(rows[1]).toHaveTextContent('₹250.50');
    expect(rows[1]).toHaveTextContent('₹501.00');
    expect(rows[1]).toHaveTextContent('Sent');
    expect(rows[2]).toHaveTextContent('Not set');
    expect(rows[2]).toHaveTextContent('₹120.00');

    const totals = screen.getByTestId('quote-group-totals');
    expect(screen.getByTestId('quote-group-parts-subtotal')).toHaveTextContent('₹721.00');
    expect(totals).toHaveTextContent('Sanding');
    expect(totals).toHaveTextContent('₹150.00');
    expect(screen.getByTestId('quote-group-discount')).toHaveTextContent('-₹87.10');
    expect(screen.getByTestId('quote-group-tax')).toHaveTextContent('₹141.11');
    expect(screen.getByTestId('quote-group-shipping')).toHaveTextContent('₹95.00');
    expect(screen.getByTestId('quote-group-total')).toHaveTextContent('₹1,020.01');
    // Not the parts sum the quotes list shows: say what this total includes.
    expect(totals).toHaveTextContent('Quote total (incl. GST and delivery)');
  });

  it('says the order is created when the customer accepts, instead of "-"', () => {
    renderWith(current, group);
    expect(screen.getByTestId('quote-no-order')).toHaveTextContent('Created when the customer accepts');
  });

  it('says "No order" for a rejected quote that never got one', () => {
    renderWith({ ...current, status: 'rejected' }, undefined);
    expect(screen.getByTestId('quote-no-order')).toHaveTextContent(/^No order$/);
  });

  it('shows no parts section for a one-part quote', () => {
    renderWith(current, { ...group, items: [current] });
    expect(screen.queryByTestId('quote-group-parts')).not.toBeInTheDocument();
  });

  it('says "Not set" for a missing material and no "layers" word when layers are unknown', () => {
    renderWith({ ...current, material: null, layers: null }, undefined);
    const material = screen.getByText('Material').closest('div')!;
    expect(within(material).getByText('Not set')).toBeInTheDocument();
    const layers = screen.getByText('Layers').closest('div')!;
    // Only the label says "Layers"; the value is a bare dash.
    expect(layers.textContent).toBe('Layers—');
  });
});

// A quote with no order is accepted as a whole on the customer's page, so it
// must be sent as a whole: Send used to send this one part only.
describe('InternalQuoteDetail: sending a quote (Metorite 1559)', () => {
  const draft = { ...current, status: 'draft' };
  const draftGroup = { ...group, items: group.items.map((p) => ({ ...p, status: 'draft' })) };

  beforeEach(() => {
    vi.mocked(sendQuote).mockReset().mockResolvedValue({ emailSent: true });
    vi.mocked(sendQuoteGroup).mockReset().mockResolvedValue({ emailSent: true });
  });

  it('sends every part of a no-order quote through the group endpoint', async () => {
    renderWith(draft, draftGroup);
    const send = screen.getByRole('button', { name: /send/i });
    await act(async () => { fireEvent.click(send); });
    expect(sendQuoteGroup).toHaveBeenCalledWith(GROUP);
    expect(sendQuote).not.toHaveBeenCalled();
    expect(send).toHaveTextContent('Send all 3 parts to customer');
  });

  // Sent one part at a time, the customer's Accept (PATCH /groups/{lineId}/status)
  // answered 404, so a one-part quote goes through the group endpoint too.
  it('sends a one-part no-order quote through the group endpoint', async () => {
    renderWith(draft, { ...draftGroup, items: [draft] });
    const send = screen.getByRole('button', { name: /send/i });
    await act(async () => { fireEvent.click(send); });
    expect(sendQuoteGroup).toHaveBeenCalledWith(GROUP);
    expect(sendQuote).not.toHaveBeenCalled();
    expect(send).toHaveTextContent('Send to Customer');
  });

  it('sends a part of an order with its order, as before', async () => {
    renderWith({ ...draft, order: { id: 'ord-1', orderNumber: 'FW-1', status: 'placed' } }, draftGroup);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send Order Quote to Customer' })); });
    expect(sendQuote).toHaveBeenCalledWith('ql-2');
    expect(sendQuoteGroup).not.toHaveBeenCalled();
  });

  it('sends a part saved before quote groups the single-part way, as before', async () => {
    renderWith({ ...draft, quoteGroupId: null }, undefined);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Send to Customer' })); });
    expect(sendQuote).toHaveBeenCalledWith('ql-2');
    expect(sendQuoteGroup).not.toHaveBeenCalled();
  });
});
