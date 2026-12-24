import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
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

describe('rejecting a quote (#376)', () => {
  beforeEach(() => {
    window.fetch = vi.fn(async (url: string, init?: RequestInit) => ({
      ok: true, status: 200,
      json: async () => (init?.method === 'PATCH' ? { items: [] } : group),
    })) as any;
  });

  it('asks for a reason and sends it with the rejection', async () => {
    render(
      <MemoryRouter initialEntries={['/quotes/g1']}>
        <Routes><Route path="/quotes/:id" element={<QuoteDetailPage />} /></Routes>
      </MemoryRouter>,
    );
    fireEvent.click(await screen.findByRole('button', { name: /decline quote/i }));

    const confirm = screen.getAllByRole('button', { name: /^decline quote$/i }).at(-1)!;
    expect(confirm).toBeDisabled();   // no reason chosen yet

    fireEvent.click(screen.getByLabelText('Other'));
    expect(confirm).toBeDisabled();   // "Other" needs an explanation
    fireEvent.change(screen.getByLabelText('Details'), { target: { value: 'Need it in nylon' } });
    expect(confirm).not.toBeDisabled();

    fireEvent.click(confirm);
    await waitFor(() => {
      const patch = (window.fetch as any).mock.calls.find((c: any[]) => c[1]?.method === 'PATCH');
      expect(patch[0]).toContain('/api/quotes/groups/g1/status');
      expect(JSON.parse(patch[1].body)).toEqual({ status: 'rejected', reasonCode: 'other', reason: 'Need it in nylon' });
    });
  });
});
