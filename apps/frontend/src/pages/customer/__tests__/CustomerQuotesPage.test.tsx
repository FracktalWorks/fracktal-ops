import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, cleanup } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import CustomerQuotesPage from '../CustomerQuotesPage';

vi.mock('@/lib/api', () => ({
  getAuthHeaders: () => ({ Authorization: 'Bearer mock-token' }),
}));

const HASH = 'f096a4e9e1556936a2932628c3c250041f8a739901b854cf642d78019d5e2a4f';

const baseQuote = {
  status: 'accepted' as const,
  quantity: 1,
  calculatedPrice: 1000,
  taxAmount: 180,
  shippingPrice: 0,
  totalAmount: 1180,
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

  it('multi-part quote returns merged row from backend with single shipping and agrees with summary', async () => {
    // The backend merges multi-part quotes into one row with shipping added once
    const multiPartQuote = [
      {
        ...baseQuote,
        id: 'gid-1',
        quoteGroupId: 'gid-1',
        fileName: 'Project (4 files)',
        calculatedPrice: 400,
        quantity: 1,
        subtotal: 400,
        taxAmount: 72,
        shippingPrice: 40,
        totalAmount: 512,
        status: 'sent',
      },
    ];

    window.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ quotes: multiPartQuote }),
    } as any);

    render(
      <MemoryRouter>
        <CustomerQuotesPage />
      </MemoryRouter>
    );

    // Wait for load
    await waitFor(() => {
      // 400 subtotal + 72 tax + 40 shipping = 512
      // Both the card total and the Active Quote Value summary display ₹512
      expect(screen.getAllByText('₹512')).toHaveLength(2);
    });

    // Should render ONE card for the quote group
    expect(screen.getByText('Project (4 files)')).toBeInTheDocument();

    // Active Quote Value summary stat should be ₹512
    const totalStat = screen.getByText('Active Quote Value').previousSibling;
    expect(totalStat).toHaveTextContent('₹512');

    // Total Quotes count should be 1 quote group
    const quotesCountStat = screen.getByText('Total Quotes').previousSibling;
    expect(quotesCountStat).toHaveTextContent('1');
  });

  it('independent quote groups each receive their own shipping once, and card totals agree with summary', async () => {
    const independentGroups = [
      // Group 1: 2 lines with ₹40 shipping -> subtotal 200, tax 36, shipping 40 = 276
      {
        ...baseQuote,
        id: 'g1',
        quoteGroupId: 'g1',
        fileName: 'Project (2 files)',
        calculatedPrice: 200,
        quantity: 1,
        subtotal: 200,
        taxAmount: 36,
        shippingPrice: 40,
        totalAmount: 276,
        status: 'sent',
      },
      // Group 2: 2 lines with ₹50 shipping -> subtotal 400, tax 72, shipping 50 = 522
      {
        ...baseQuote,
        id: 'g2',
        quoteGroupId: 'g2',
        fileName: 'Project (2 files)',
        calculatedPrice: 400,
        quantity: 1,
        subtotal: 400,
        taxAmount: 72,
        shippingPrice: 50,
        totalAmount: 522,
        status: 'sent',
      },
    ];

    window.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ quotes: independentGroups }),
    } as any);

    render(
      <MemoryRouter>
        <CustomerQuotesPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('₹276')).toBeInTheDocument();
      expect(screen.getByText('₹522')).toBeInTheDocument();
    });

    // Active Quote Value = 276 + 522 = 798
    const totalStat = screen.getByText('Active Quote Value').previousSibling;
    expect(totalStat).toHaveTextContent('₹798');

    // Total Quotes count = 2
    const quotesCountStat = screen.getByText('Total Quotes').previousSibling;
    expect(quotesCountStat).toHaveTextContent('2');
  });

  it('order-backed quotes use authoritative order deliveryCost', async () => {
    const orderQuotes = [
      {
        ...baseQuote,
        id: 'g-ord',
        quoteGroupId: 'g-ord',
        orderId: 'o1',
        order: { id: 'o1', orderNumber: 'FW-900', status: 'placed', deliveryCost: 65 },
        fileName: 'Project (2 files)',
        calculatedPrice: 400,
        quantity: 1,
        subtotal: 400,
        taxAmount: 72,
        shippingPrice: 65,
        totalAmount: 537,
        status: 'sent',
      },
    ];

    window.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ quotes: orderQuotes }),
    } as any);

    render(
      <MemoryRouter>
        <CustomerQuotesPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      // subtotal 400 + tax 72 + shipping 65 = 537
      // Both the card total and the Active Quote Value summary display ₹537
      expect(screen.getAllByText('₹537')).toHaveLength(2);
    });

    const totalStat = screen.getByText('Active Quote Value').previousSibling;
    expect(totalStat).toHaveTextContent('₹537');
  });

  it('excludes rejected and expired sent quotes from Active Quote Value', async () => {
    const mixedQuotes = [
      { ...baseQuote, id: 'active', quoteGroupId: 'g-act', calculatedPrice: 100, quantity: 1, taxAmount: 18, shippingPrice: 40, totalAmount: 158, status: 'sent' },
      { ...baseQuote, id: 'rejected', quoteGroupId: 'g-rej', calculatedPrice: 200, quantity: 1, taxAmount: 36, shippingPrice: 40, totalAmount: 276, status: 'rejected' },
      {
        ...baseQuote,
        id: 'expired',
        quoteGroupId: 'g-exp',
        calculatedPrice: 300,
        quantity: 1,
        taxAmount: 54,
        shippingPrice: 40,
        totalAmount: 394,
        status: 'sent',
        expiresAt: '2020-01-01T00:00:00Z',
      },
    ];

    window.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ quotes: mixedQuotes }),
    } as any);

    render(
      <MemoryRouter>
        <CustomerQuotesPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      // Only active quote (100 + 18 + 40 = 158) is counted in Active Quote Value
      const totalStat = screen.getByText('Active Quote Value').previousSibling;
      expect(totalStat).toHaveTextContent('₹158');
    });

    // Awaiting review count should be 1 (only active sent, not expired)
    const awaitingStat = screen.getByText('Awaiting Your Review').previousSibling;
    expect(awaitingStat).toHaveTextContent('1');
  });
});
