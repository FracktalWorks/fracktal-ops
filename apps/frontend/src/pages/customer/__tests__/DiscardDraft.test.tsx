import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import OrdersListPage from '../OrdersListPage';
import { useCustomerAuthStore } from '@/store/authStore';

const mockNavigate = vi.fn();
vi.mock('react-router-dom', async () => ({
  ...(await vi.importActual<object>('react-router-dom')),
  useNavigate: () => mockNavigate,
}));
vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/api')>()), getAuthHeaders: () => ({ Authorization: 'Bearer t' }) }));
const toast = vi.fn();
vi.mock('@/hooks/use-toast', () => ({ toast: (...a: unknown[]) => toast(...a) }));

const drafts = [
  { id: 'd1', orderNumber: 'FW-ONE', status: 'model_confirmed', totalAmount: 500, placedAt: '2026-12-10T00:00:00Z',
    items: [{ id: 'i1', quantity: 1 }], pricesExpiredAt: null },
  { id: 'd2', orderNumber: 'FW-TWO', status: 'model_confirmed', totalAmount: 900, placedAt: '2026-12-11T00:00:00Z',
    items: [{ id: 'i2', quantity: 1 }], pricesExpiredAt: null },
];

let discardStatus = 200;
let posts: string[] = [];

describe('discarding a draft (#574)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    posts = [];
    discardStatus = 200;
    useCustomerAuthStore.setState({ user: { id: 'u1', email: 'a@b.c' } as any });
    window.fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === 'POST') {
        posts.push(String(url));
        return {
          ok: discardStatus < 400,
          status: discardStatus,
          json: async () => (discardStatus < 400 ? { status: 'cancelled' } : { detail: 'Order FW-ONE has already been checked out, so it can\'t be discarded.' }),
        };
      }
      return { ok: true, json: async () => ({ orders: String(url).includes('status_filter=model_confirmed') ? drafts : [] }) };
    }) as any;
  });

  it('asks first, then discards and removes only that draft', async () => {
    render(<MemoryRouter><OrdersListPage /></MemoryRouter>);
    fireEvent.click(await screen.findByTestId('discard-draft-d1'));
    // Clicking Discard on the card never opens checkout.
    expect(mockNavigate).not.toHaveBeenCalled();
    expect(await screen.findByText('Discard FW-ONE?')).toBeInTheDocument();
    expect(posts).toHaveLength(0);

    fireEvent.click(screen.getByTestId('discard-draft-confirm'));
    await waitFor(() => expect(posts).toEqual([expect.stringMatching(/\/api\/customers\/orders\/d1\/discard$/)]));
    await waitFor(() => expect(document.getElementById('awaiting-checkout-d1')).toBeNull());
    expect(document.getElementById('awaiting-checkout-d2')).not.toBeNull();
  });

  it('a click on the dialog backdrop never opens checkout', async () => {
    render(<MemoryRouter><OrdersListPage /></MemoryRouter>);
    fireEvent.click(await screen.findByTestId('discard-draft-d1'));
    await screen.findByText('Discard FW-ONE?');
    const overlay = document.querySelector('[data-state="open"][class*="inset-0"]:not([role])');
    expect(overlay).not.toBeNull();
    fireEvent.click(overlay!);
    expect(mockNavigate).not.toHaveBeenCalled();
  });

  it('tells the sidebar its count changed', async () => {
    const changed = vi.fn();
    window.addEventListener('fracktal:drafts-changed', changed);
    render(<MemoryRouter><OrdersListPage /></MemoryRouter>);
    fireEvent.click(await screen.findByTestId('discard-draft-d1'));
    fireEvent.click(await screen.findByTestId('discard-draft-confirm'));
    await waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
    window.removeEventListener('fracktal:drafts-changed', changed);
  });

  it('keeping it sends nothing', async () => {
    render(<MemoryRouter><OrdersListPage /></MemoryRouter>);
    fireEvent.click(await screen.findByTestId('discard-draft-d1'));
    fireEvent.click(await screen.findByRole('button', { name: /keep it/i }));
    await waitFor(() => expect(screen.queryByText('Discard FW-ONE?')).toBeNull());
    expect(posts).toHaveLength(0);
    expect(document.getElementById('awaiting-checkout-d1')).not.toBeNull();
  });

  it('a refusal (already checked out) keeps the draft and says why', async () => {
    discardStatus = 409;
    render(<MemoryRouter><OrdersListPage /></MemoryRouter>);
    fireEvent.click(await screen.findByTestId('discard-draft-d1'));
    fireEvent.click(await screen.findByTestId('discard-draft-confirm'));
    await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.objectContaining({
      variant: 'destructive', description: expect.stringMatching(/already been checked out/),
    })));
    expect(document.getElementById('awaiting-checkout-d1')).not.toBeNull();
  });
});
