import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import OrdersListPage from '../OrdersListPage';
import { useCustomerAuthStore } from '@/store/authStore';

const mockNavigate = vi.fn();
vi.mock('react-router-dom', async () => ({
  ...(await vi.importActual<object>('react-router-dom')),
  useNavigate: () => mockNavigate,
}));
vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/api')>()), getAuthHeaders: () => ({ Authorization: 'Bearer t' }) }));

const drafts = [
  { id: 'd-fresh', orderNumber: 'FW-FRESH', status: 'model_confirmed', totalAmount: 500, placedAt: '2026-10-14T00:00:00Z',
    items: [{ id: 'i1', quantity: 1 }], pricesExpiredAt: null },
  { id: 'd-stale', orderNumber: 'FW-STALE', status: 'model_confirmed', totalAmount: 900, placedAt: '2026-09-01T00:00:00Z',
    items: [{ id: 'i2', quantity: 1 }], pricesExpiredAt: '2026-10-01T00:00:00Z' },
];

describe('Awaiting checkout drafts (#397)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useCustomerAuthStore.setState({ user: { id: 'u1', email: 'a@b.c' } as any });
    window.fetch = vi.fn(async (url: string) => ({
      ok: true,
      json: async () => ({ orders: String(url).includes('status_filter=model_confirmed') ? drafts : [] }),
    })) as any;
  });

  it('a draft with expired prices says so and cannot be checked out', async () => {
    render(<MemoryRouter><OrdersListPage /></MemoryRouter>);
    expect(await screen.findByTestId('prices-expired-d-stale')).toHaveTextContent(/Prices expired on .*press Calculate/);
    expect(document.getElementById('continue-to-checkout-d-stale')).toBeNull();

    fireEvent.click(document.getElementById('awaiting-checkout-d-stale')!);
    expect(mockNavigate).not.toHaveBeenCalled();

    fireEvent.click(document.getElementById('continue-to-checkout-d-fresh')!);
    expect(mockNavigate).toHaveBeenCalledWith('/checkout?orderId=d-fresh');
  });
});
