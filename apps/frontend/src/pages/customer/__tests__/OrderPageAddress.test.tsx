import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, waitFor, cleanup } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import OrderPage from '../OrderPage';
import axios from 'axios';

vi.mock('axios');
vi.mock('@/lib/api', () => ({
  getAuthHeaders: () => ({ Authorization: 'Bearer mock-token' }),
  extractErrorMessage: (err: any) => err?.message || 'Error loading order',
}));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));

// Orders store standard/express/pickup; the page checked for 'courier' (the
// checkout form's word), so a customer never saw their own delivery address
// (2026-10-27 review of #453).
const order = (deliveryMethod: string) => ({
  id: 'o-addr', orderNumber: 'FW-ADDR-1', status: 'placed', deliveryMethod,
  subtotal: 100, deliveryCost: 40, taxAmount: 18, totalAmount: 158, placedAt: new Date().toISOString(),
  billingName: 'Asha Rao', contactEmail: 'asha@example.com',
  deliveryLine1: '12 MG Road', deliveryCity: 'Bengaluru', deliveryPincode: '560001',
  customer: { name: 'Asha Rao', email: 'asha@example.com', address: 'Old Address 1' },
  items: [{ id: 'i1', fileName: 'part.stl', quantity: 1, unitPrice: 100, totalPrice: 100 }],
});

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/order/o-addr']}>
      <Routes><Route path="/order/:id" element={<OrderPage />} /></Routes>
    </MemoryRouter>,
  );
}

describe('OrderPage delivery address', () => {
  afterEach(() => { cleanup(); vi.restoreAllMocks(); });

  it('shows the address saved on a delivery order, not the profile', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: order('standard') });
    renderPage();
    await waitFor(() => expect(screen.getByText('FW-ADDR-1')).toBeInTheDocument());
    expect(screen.getByText(/12 MG Road/)).toBeInTheDocument();
    expect(screen.queryByText(/Old Address 1/)).not.toBeInTheDocument();
  });

  it('shows no address for a pickup order', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: order('pickup') });
    renderPage();
    await waitFor(() => expect(screen.getByText('FW-ADDR-1')).toBeInTheDocument());
    expect(screen.queryByText(/12 MG Road/)).not.toBeInTheDocument();
  });

  it('shows the tracking number in Delivery Details when set and ignores legacy CART_SNAPSHOT notes', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: { ...order('standard'), status: 'delivered', trackingNumber: 'dtdc 5689558265' },
    });
    renderPage();
    await waitFor(() => expect(screen.getByTestId('order-tracking-number')).toBeInTheDocument());
    expect(screen.getByTestId('order-tracking-number')).toHaveTextContent('dtdc 5689558265');
    expect(screen.getByTestId('order-tracking-number')).toHaveTextContent('Tracking number');
    cleanup();

    vi.mocked(axios.get).mockResolvedValueOnce({
      data: { ...order('standard'), status: 'delivered', trackingNumber: '[CART_SNAPSHOT] old' },
    });
    renderPage();
    await waitFor(() => expect(screen.getByText('FW-ADDR-1')).toBeInTheDocument());
    expect(screen.queryByTestId('order-tracking-number')).not.toBeInTheDocument();
  });
});
