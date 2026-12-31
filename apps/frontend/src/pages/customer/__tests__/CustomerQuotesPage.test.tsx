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

  it('sums only active non-expired sent/quoted quotes for Active Quote Value and Awaiting Your Review', async () => {
    const future = new Date(Date.now() + 86_400_000 * 7).toISOString();
    const past = new Date(Date.now() - 86_400_000 * 7).toISOString();
    window.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        quotes: [
          { ...baseQuote, id: 'q-sent-1', status: 'sent', expiresAt: future, calculatedPrice: 4687.62, quantity: 1, taxAmount: 843.77, shippingPrice: 40, fileName: 'active1.stl' },
          { ...baseQuote, id: 'q-sent-2', status: 'quoted', expiresAt: future, calculatedPrice: 1144.22, quantity: 1, taxAmount: 205.96, shippingPrice: 40, fileName: 'active2.stl' },
          { ...baseQuote, id: 'q-expired', status: 'sent', expiresAt: past, calculatedPrice: 500, quantity: 1, taxAmount: 90, shippingPrice: 40, fileName: 'expired.stl' },
          { ...baseQuote, id: 'q-accepted', status: 'accepted', calculatedPrice: 2566.38, quantity: 1, taxAmount: 461.95, shippingPrice: 40, fileName: 'accepted.stl' },
          { ...baseQuote, id: 'q-cancelled', status: 'cancelled', calculatedPrice: 3810, quantity: 1, taxAmount: 685.72, shippingPrice: 40, fileName: 'cancelled.stl' },
          { ...baseQuote, id: 'q-rejected', status: 'rejected', calculatedPrice: 1000, quantity: 1, taxAmount: 180, shippingPrice: 40, fileName: 'rejected.stl' },
          { ...baseQuote, id: 'q-superseded', status: 'superseded', calculatedPrice: 1000, quantity: 1, taxAmount: 180, shippingPrice: 40, fileName: 'superseded.stl' },
        ],
      }),
    } as any);

    render(
      <MemoryRouter>
        <CustomerQuotesPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('active1.stl')).toBeInTheDocument();
    });

    // Only the 2 non-expired active quotes count: 5571.39 + 1390.18 = 6961.57
    const valueCard = screen.getByText('Active Quote Value').parentElement!;
    expect(valueCard).toHaveTextContent('₹6,961.57');

    const awaitingCard = screen.getByText('Awaiting Your Review').parentElement!;
    expect(awaitingCard).toHaveTextContent('2');

    const totalCard = screen.getByText('Total Quotes').parentElement!;
    expect(totalCard).toHaveTextContent('7');
  });

  it('shows ₹0.00 Active Quote Value and hides Review required banner when no quotes await review', async () => {
    window.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        quotes: [
          { ...baseQuote, id: 'q-acc', status: 'accepted', calculatedPrice: 1000, quantity: 1, taxAmount: 180, shippingPrice: 40, fileName: 'accepted.stl' },
          { ...baseQuote, id: 'q-can', status: 'cancelled', calculatedPrice: 2000, quantity: 1, taxAmount: 360, shippingPrice: 40, fileName: 'cancelled.stl' },
        ],
      }),
    } as any);

    render(
      <MemoryRouter>
        <CustomerQuotesPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('accepted.stl')).toBeInTheDocument();
    });

    expect(screen.getByText('Active Quote Value').parentElement).toHaveTextContent('₹0.00');
    expect(screen.getByText('Awaiting Your Review').parentElement).toHaveTextContent('0');
    expect(screen.queryByText('Review required')).not.toBeInTheDocument();
  });

  it('shows Awaiting payment (not Awaiting your reply) when a sent quote belongs to a pending_payment order', async () => {
    window.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        quotes: [
          {
            ...baseQuote,
            id: 'q-fw-pending',
            status: 'sent',
            calculatedPrice: 4687.62,
            quantity: 1,
            taxAmount: 843.77,
            shippingPrice: 40,
            fileName: 'lamp holder.stl',
            order: { id: 'o-fw', orderNumber: 'FW-1A297D32F88', status: 'pending_payment' },
          },
          {
            ...baseQuote,
            id: 'q-fw-sent',
            status: 'sent',
            calculatedPrice: 1144.22,
            quantity: 1,
            taxAmount: 205.96,
            shippingPrice: 40,
            fileName: 'keychain.stl',
            order: { id: 'o-fw2', orderNumber: 'FW-1A29855CF33', status: 'placed' },
          },
        ],
      }),
    } as any);

    render(
      <MemoryRouter>
        <CustomerQuotesPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('lamp holder.stl')).toBeInTheDocument();
    });

    expect(screen.getByText('Awaiting payment')).toBeInTheDocument();
    expect(screen.getAllByText('Awaiting your reply')).toHaveLength(1);
    expect(screen.getByText('Awaiting Your Review').parentElement).toHaveTextContent('1');
    expect(screen.getByText('Active Quote Value').parentElement).toHaveTextContent('₹1,390.18');
  });
});
