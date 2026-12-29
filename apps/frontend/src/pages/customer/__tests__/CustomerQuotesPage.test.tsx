import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, cleanup } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import CustomerQuotesPage from '../CustomerQuotesPage';

vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/api')>()),
  getAuthHeaders: () => ({ Authorization: 'Bearer mock-token' }),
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
});
