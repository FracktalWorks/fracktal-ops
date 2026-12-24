import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

// create(): the real @/lib/api builds its clients at import.
vi.mock('axios', () => ({ default: { post: vi.fn(), get: vi.fn(), create: () => ({ interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } } }) } }));
vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/api')>()), getAuthHeaders: () => ({ Authorization: 'Bearer t' }) }));
vi.mock('@/lib/razorpay', () => ({ openRazorpayCheckout: vi.fn(), pollForOrderPaid: vi.fn() }));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/hooks/use-toast', () => ({ toast: vi.fn() }));

import QuoteDetailPage from '../QuoteDetailPage';

// The issue's example (#566): 200 g + 300 g + 500 g, Rs 1,500 subtotal.
// Courier on the combined weight is Rs 96, so Rs 1,866 delivered or
// Rs 1,770 for pickup.
function noOrderGroup(customer: Record<string, string | null> = { name: 'Jane', email: 'j@example.com' }) {
  return {
    id: 'g1', status: 'sent', subtotal: 1500, taxAmount: 270, shippingPrice: 96, total: 1866,
    shippingIfDelivered: true, pickupTotal: 1770, createdAt: '2026-12-14T00:00:00Z',
    items: [{ id: 'q1', status: 'sent', quantity: 1, calculatedPrice: 1500, taxAmount: 270, shippingPrice: 40,
              fileName: 'bracket.stl', createdAt: '2026-12-14T00:00:00Z', customer }],
  };
}

function orderGroup() {
  return {
    id: 'g1', status: 'sent', subtotal: 1500, taxAmount: 270, shippingPrice: 150, total: 1920,
    shippingIfDelivered: false, pickupTotal: 1770, createdAt: '2026-12-14T00:00:00Z',
    items: [{ id: 'q1', status: 'sent', quantity: 1, calculatedPrice: 1500, taxAmount: 270, shippingPrice: 0,
              fileName: 'bracket.stl', createdAt: '2026-12-14T00:00:00Z',
              order: { id: 'o1', orderNumber: 'FW-1', status: 'placed' } }],
  };
}

let patches: any[] = [];

function renderWith(group: any, patchStatus = 200) {
  patches = [];
  window.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'PATCH') {
      patches.push(JSON.parse(String(init.body)));
      return { ok: patchStatus < 400, status: patchStatus, json: async () => (patchStatus < 400 ? { items: [] } : { detail: 'Shipping changed' }) };
    }
    return { ok: true, status: 200, json: async () => group };
  }) as any;
  render(
    <MemoryRouter initialEntries={['/quotes/g1']}>
      <Routes><Route path="/quotes/:id" element={<QuoteDetailPage />} /></Routes>
    </MemoryRouter>,
  );
}

describe('accepting a quote that has no order (#566)', () => {
  beforeEach(() => vi.clearAllMocks());

  it('shows shipping as "if delivered" with both totals', async () => {
    renderWith(noOrderGroup());
    expect(await screen.findByText(/shipping \(if delivered\)/i)).toBeInTheDocument();
    expect(screen.getByTestId('quote-shipping')).toHaveTextContent('₹96.00');
    expect(screen.getByTestId('quote-total')).toHaveTextContent('₹1,866.00');
    expect(screen.getByTestId('quote-pickup-total')).toHaveTextContent('₹1,770.00');
  });

  it('Approve asks Courier or Pickup before anything is sent', async () => {
    renderWith(noOrderGroup());
    fireEvent.click(await screen.findByRole('button', { name: /approve quote/i }));
    expect(await screen.findByText(/how should we get your parts/i)).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('accept-confirm'));
    expect(await screen.findByText(/choose courier or pickup/i)).toBeInTheDocument();
    expect(patches).toHaveLength(0);
  });

  it('pickup accepts at the pickup total with no address', async () => {
    renderWith(noOrderGroup());
    fireEvent.click(await screen.findByRole('button', { name: /approve quote/i }));
    fireEvent.click(await screen.findByLabelText(/pickup/i));
    expect(screen.getByTestId('accept-confirm')).toHaveTextContent('Accept for ₹1,770.00');
    fireEvent.click(screen.getByTestId('accept-confirm'));
    await waitFor(() => expect(patches).toHaveLength(1));
    expect(patches[0]).toEqual({ status: 'accepted', delivery: { method: 'pickup', expectedDeliveryCostPaise: 0 } });
  });

  it('courier needs an address, then sends it with the shipping shown', async () => {
    renderWith(noOrderGroup());
    fireEvent.click(await screen.findByRole('button', { name: /approve quote/i }));
    fireEvent.click(await screen.findByLabelText(/courier/i));
    expect(screen.getByTestId('accept-confirm')).toHaveTextContent('Accept for ₹1,866.00');
    fireEvent.click(screen.getByTestId('accept-confirm'));
    expect(await screen.findByText(/address is required/i)).toBeInTheDocument();
    expect(patches).toHaveLength(0);

    fireEvent.change(screen.getByLabelText(/^address \*/i), { target: { value: '12 MG Road' } });
    fireEvent.change(screen.getByLabelText(/^city/i), { target: { value: 'Bengaluru' } });
    fireEvent.change(screen.getByLabelText(/^state/i), { target: { value: 'Karnataka' } });
    fireEvent.change(screen.getByLabelText(/pin code/i), { target: { value: '560001' } });
    fireEvent.click(screen.getByTestId('accept-confirm'));
    await waitFor(() => expect(patches).toHaveLength(1));
    expect(patches[0].delivery).toEqual({
      method: 'courier',
      address: { line1: '12 MG Road', city: 'Bengaluru', state: 'Karnataka', postalCode: '560001', country: 'India' },
      expectedDeliveryCostPaise: 9600,
    });
  });

  it("courier fills in the customer's saved address", async () => {
    renderWith(noOrderGroup({ name: 'Jane', email: 'j@example.com', address: '5 Park St', city: 'Pune', state: 'MH', pincode: '411001' }));
    fireEvent.click(await screen.findByRole('button', { name: /approve quote/i }));
    fireEvent.click(await screen.findByLabelText(/courier/i));
    expect(screen.getByLabelText(/^address \*/i)).toHaveValue('5 Park St');
    expect(screen.getByLabelText(/pin code/i)).toHaveValue('411001');
    fireEvent.click(screen.getByTestId('accept-confirm'));
    await waitFor(() => expect(patches).toHaveLength(1));
    expect(patches[0].delivery.address.city).toBe('Pune');
  });

  it('a changed shipping figure (409) keeps the dialog and what was typed', async () => {
    renderWith(noOrderGroup(), 409);
    fireEvent.click(await screen.findByRole('button', { name: /approve quote/i }));
    fireEvent.click(await screen.findByLabelText(/courier/i));
    fireEvent.change(screen.getByLabelText(/^address \*/i), { target: { value: '12 MG Road' } });
    fireEvent.change(screen.getByLabelText(/^city/i), { target: { value: 'Bengaluru' } });
    fireEvent.change(screen.getByLabelText(/^state/i), { target: { value: 'Karnataka' } });
    fireEvent.change(screen.getByLabelText(/pin code/i), { target: { value: '560001' } });
    fireEvent.click(screen.getByTestId('accept-confirm'));
    await waitFor(() => expect(patches).toHaveLength(1));
    // The page refreshed its figures without unmounting the dialog.
    await waitFor(() => expect(screen.getByTestId('accept-confirm')).not.toBeDisabled());
    expect(screen.getByText(/how should we get your parts/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^address \*/i)).toHaveValue('12 MG Road');
    expect(screen.getByLabelText(/courier/i)).toHaveAttribute('data-state', 'checked');
  });

  it('a quote for an existing order accepts straight away, keeping its delivery', async () => {
    renderWith(orderGroup());
    expect(await screen.findByText(/^delivery$/i)).toBeInTheDocument();
    expect(screen.queryByTestId('quote-pickup-total')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /approve quote/i }));
    await waitFor(() => expect(patches).toHaveLength(1));
    expect(patches[0]).toEqual({ status: 'accepted' });
  });
});
