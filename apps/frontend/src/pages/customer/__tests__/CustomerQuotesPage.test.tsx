import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import CustomerQuotesPage from '../CustomerQuotesPage';

vi.mock('@/lib/api', () => ({
  getAuthHeaders: () => ({ Authorization: 'Bearer test-token' }),
}));

describe('CustomerQuotesPage status handling', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders cancelled, viewed, and unknown statuses without crashing and excludes cancelled from active value', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({
          quotes: [
            {
              id: 'q-cancelled',
              status: 'cancelled',
              quantity: 1,
              calculatedPrice: 500,
              taxAmount: 90,
              shippingPrice: 40,
              fileName: 'recalled.stl',
              createdAt: '2026-12-15T10:00:00Z',
            },
            {
              id: 'q-viewed',
              status: 'viewed',
              quantity: 1,
              calculatedPrice: 1000,
              taxAmount: 180,
              shippingPrice: 0,
              fileName: 'active.stl',
              createdAt: '2026-12-16T10:00:00Z',
            },
            {
              id: 'q-unknown',
              status: 'superseded',
              quantity: 1,
              calculatedPrice: 100,
              taxAmount: 18,
              shippingPrice: 0,
              fileName: 'legacy.stl',
              createdAt: '2026-12-14T10:00:00Z',
            },
          ],
        }),
      }),
    );

    render(
      <MemoryRouter>
        <CustomerQuotesPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText('recalled.stl')).toBeInTheDocument();
    });
    expect(screen.getByText('Cancelled')).toBeInTheDocument();
    expect(screen.getByText('Pending Review')).toBeInTheDocument();
    expect(screen.getByText('superseded')).toBeInTheDocument();
    // Active Quote Value excludes cancelled (500+90+40=630), sums viewed (1180) + unknown (118) = 1298.
    expect(screen.getByText('₹1,298')).toBeInTheDocument();
  });
});
