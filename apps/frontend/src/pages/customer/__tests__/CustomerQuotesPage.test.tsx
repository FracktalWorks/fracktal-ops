import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, cleanup } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import CustomerQuotesPage from '../CustomerQuotesPage';

const { getAuthHeadersMock } = vi.hoisted(() => ({
  getAuthHeadersMock: vi.fn<() => Record<string, string>>(() => ({ Authorization: 'Bearer mock-token' })),
}));

vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/api')>()),
  getAuthHeaders: () => getAuthHeadersMock(),
}));

const HASH = 'f096a4e9e1556936a2932628c3c250041f8a739901b854cf642d78019d5e2a4f';

const baseQuote = {
  status: 'accepted',
  quantity: 1,
  calculatedPrice: 1000,
  taxAmount: 180,
  shippingPrice: 0,
  createdAt: new Date().toISOString(),
  material: { id: 'm1', name: 'PEEK' },
};

describe('CustomerQuotesPage — card title', () => {
  beforeEach(() => {
    getAuthHeadersMock.mockReturnValue({ Authorization: 'Bearer mock-token' });
    window.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        quotes: [
          { ...baseQuote, id: 'q1', fileName: 'ribbon_70.stl', folderPath: `uploads/${HASH}` },
          { ...baseQuote, id: 'q2', folderPath: `uploads/${HASH}` },
        ],
      }),
    } as any);
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('shows the file name, never the hash from folderPath', async () => {
    render(
      <MemoryRouter>
        <CustomerQuotesPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('ribbon_70.stl')).toBeInTheDocument();
    });
    expect(screen.getByText('Part Model')).toBeInTheDocument();
    expect(screen.queryByText(HASH)).not.toBeInTheDocument();
  });

  it('renders mapped extra statuses and falls back safely for unknown statuses', async () => {
    window.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        quotes: [
          { ...baseQuote, id: 'q-sup', status: 'superseded', fileName: 'old.stl' },
          { ...baseQuote, id: 'q-unk', status: 'some_future_status', fileName: 'future.stl' },
        ],
      }),
    } as any);

    render(
      <MemoryRouter>
        <CustomerQuotesPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('old.stl')).toBeInTheDocument();
    });
    expect(screen.getByText('Superseded')).toBeInTheDocument();
    expect(screen.getByText('future.stl')).toBeInTheDocument();
    expect(screen.getByText('Some future status')).toBeInTheDocument();
  });

  it('shows a login prompt without calling /api/customers/quotes when logged out', async () => {
    getAuthHeadersMock.mockReturnValue({ 'Content-Type': 'application/json' });
    const fetchSpy = vi.fn();
    window.fetch = fetchSpy as any;

    render(
      <MemoryRouter>
        <CustomerQuotesPage />
      </MemoryRouter>
    );

    expect(await screen.findByTestId('quotes-sign-in-prompt')).toBeInTheDocument();
    expect(screen.getByText('Log in to view your quotes')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /sign in/i })).toHaveAttribute('href', '/login');
    expect(screen.queryByText('Failed to Load Quotes')).not.toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('shows the login prompt instead of Failed to Load Quotes when the server returns 401', async () => {
    window.fetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 401,
      json: async () => ({ detail: 'Not authenticated' }),
    }) as any;

    render(
      <MemoryRouter>
        <CustomerQuotesPage />
      </MemoryRouter>
    );

    expect(await screen.findByTestId('quotes-sign-in-prompt')).toBeInTheDocument();
    expect(screen.queryByText('Failed to Load Quotes')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /try again/i })).not.toBeInTheDocument();
  });
});
