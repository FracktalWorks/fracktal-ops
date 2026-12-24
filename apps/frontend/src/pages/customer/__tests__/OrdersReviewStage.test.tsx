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

const placed = (id: string, reviewStage: string | null) => ({
  id, orderNumber: `FW-${id}`, status: 'placed', reviewBeforePayment: true, reviewStage, totalAmount: 7072.78,
  placedAt: '2026-10-16T05:00:00Z', items: [{ id: 'i', quantity: 1 }],
});

describe('My Orders while a submitted order waits for its quote (no email yet)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useCustomerAuthStore.setState({ user: { id: 'u1', email: 'a@b.c' } as any });
    window.fetch = vi.fn(async (url: string) => ({
      ok: true,
      json: async () => ({ orders: String(url).includes('status_filter=model_confirmed') ? [] : [placed('A', 'needs_quote'), placed('B', 'quote_sent')] }),
    })) as any;
  });

  it('under review shows no payable total; a sent quote says so and links to it', async () => {
    render(<MemoryRouter><OrdersListPage /></MemoryRouter>);
    expect(await screen.findByText('Under review')).toBeInTheDocument();
    expect(screen.getByText('Quote ready')).toBeInTheDocument();
    expect(screen.queryByText(/7,072/)).not.toBeInTheDocument();
    expect(screen.getAllByText('Priced in your quote')).toHaveLength(2);

    fireEvent.click(screen.getByTestId('view-quote-B'));
    expect(mockNavigate).toHaveBeenCalledWith('/order/B');
  });
});
