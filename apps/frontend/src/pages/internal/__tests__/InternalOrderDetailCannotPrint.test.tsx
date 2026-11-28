import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import InternalOrderDetail from '../InternalOrderDetail';

vi.mock('@/hooks/use-toast', () => ({
  toast: vi.fn(),
  useToast: () => ({ toast: vi.fn() }),
}));

vi.mock('@/components/parts/ModelThumbnail', () => ({
  ModelThumbnail: () => null,
}));

vi.mock('@/components/quote/ModelViewer', () => ({
  ModelViewer: () => null,
}));

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>();
  return {
    ...actual,
    getAuthHeaders: () => ({ Authorization: 'Bearer test-token' }),
  };
});

describe('InternalOrderDetail cannotPrint structured flag (#475)', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('reads cannotPrint exclusively rather than substring-matching reviewReason', async () => {
    // Item 1 matches what update_order_item_review returns after marking cannotPrint=true:
    // reviewReason="cannot_print", operatorNotes="Thin wall 0.4mm" (no "cannot be printed" text), cannotPrint=true.
    // Item 2 has reviewReason mentioning "unprintable" in free text, but cannotPrint=false.
    const mockOrder = {
      id: 'ord-cp-1',
      orderNumber: 'FW-CP-100',
      status: 'placed',
      reviewBeforePayment: true,
      reviewStage: 'needs_quote',
      placedAt: '2026-11-28T10:00:00Z',
      subtotal: 500,
      taxAmount: 90,
      deliveryCost: 0,
      totalAmount: 590,
      customer: {
        id: 'c1',
        name: 'Test Customer',
        email: 'cust@example.com',
        phone: '9999999999',
      },
      quoteLineItems: [],
      items: [
        {
          id: 'item-unprintable',
          fileName: 'thin-bracket.stl',
          quantity: 1,
          unitPrice: 0,
          totalPrice: 0,
          reviewReason: 'cannot_print',
          operatorNotes: 'Thin wall 0.4mm',
          cannotPrint: true,
        },
        {
          id: 'item-printable',
          fileName: 'solid-block.stl',
          quantity: 1,
          unitPrice: 500,
          totalPrice: 500,
          reviewReason: 'Checked unprintable risk: geometry is safe',
          operatorNotes: null,
          cannotPrint: false,
        },
      ],
    };

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => mockOrder,
      })
    );

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/dashboard/orders/ord-cp-1']}>
          <Routes>
            <Route path="/dashboard/orders/:id" element={<InternalOrderDetail />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('FW-CP-100')).toBeInTheDocument();
    });

    // Item marked cannotPrint: true renders as unprintable
    expect(screen.getByTestId('unprintable-badge-item-unprintable')).toHaveTextContent('Cannot be printed');
    expect(screen.getByText('Thin wall 0.4mm')).toBeInTheDocument();

    // Item with cannotPrint: false is NOT treated as unprintable despite "unprintable" in reviewReason
    expect(screen.queryByTestId('unprintable-badge-item-printable')).not.toBeInTheDocument();
  });
});
