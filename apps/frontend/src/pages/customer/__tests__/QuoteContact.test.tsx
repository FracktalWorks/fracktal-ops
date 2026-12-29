import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/api')>()), getAuthHeaders: () => ({ Authorization: 'Bearer t' }) }));
vi.mock('@/lib/razorpay', () => ({ openRazorpayCheckout: vi.fn(), pollForOrderPaid: vi.fn() }));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));

import QuoteDetailPage from '../QuoteDetailPage';

const group = {
  id: 'g1', status: 'sent', subtotal: 1000, taxAmount: 180, shippingPrice: 0, createdAt: '2026-10-15T00:00:00Z',
  items: [{ id: 'q1', status: 'sent', quantity: 1, calculatedPrice: 1000, taxAmount: 180, shippingPrice: 0,
            fileName: 'bracket.stl', createdAt: '2026-10-15T00:00:00Z' }],
};

describe('quote page contact address (owner decision 2026-12-29)', () => {
  beforeEach(() => {
    window.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => group })) as any;
  });

  it('links to 3dprint@fracktal.in', async () => {
    render(
      <MemoryRouter initialEntries={['/quotes/g1']}>
        <Routes><Route path="/quotes/:id" element={<QuoteDetailPage />} /></Routes>
      </MemoryRouter>,
    );
    const link = await screen.findByRole('link', { name: '3dprint@fracktal.in' });
    expect(link).toHaveAttribute('href', 'mailto:3dprint@fracktal.in');
    expect(screen.queryByText(/quotes@fracktal\.in/)).toBeNull();
  });
});
