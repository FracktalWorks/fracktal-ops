import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, cleanup, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import axios from 'axios';
import OrderPage from '../OrderPage';

// #645: a part our engineers price shows no price on the submitted order,
// and the total says it doesn't include that part yet.

vi.mock('axios', () => {
  const client = {
    get: vi.fn(),
    post: vi.fn(),
    interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    defaults: { timeout: 200000 },
  };
  return { default: { ...client, create: vi.fn(() => client) } };
});
vi.mock('@/hooks/use-toast', () => ({ toast: vi.fn() }));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));

const reviewOrder = (overrides: Record<string, any> = {}) => ({
  id: 'order-645', orderNumber: 'FW-645', status: 'placed', reviewBeforePayment: true, reviewStage: 'needs_quote',
  deliveryMethod: 'courier', subtotal: 0, deliveryCost: 40, taxAmount: 0, totalAmount: 40,
  placedAt: new Date().toISOString(),
  items: [{
    id: 'i1', fileName: 'fixture_crocodile_RapidTool.stl', quantity: 1, unitPrice: 0, totalPrice: 0,
    reviewReason: 'DFM consult (score 30)',
  }],
  ...overrides,
});

function renderOrderPage() {
  return render(
    <MemoryRouter initialEntries={['/order/order-645']}>
      <Routes><Route path="/order/:id" element={<OrderPage />} /></Routes>
    </MemoryRouter>,
  );
}

describe('OrderPage: parts in engineer review (#645)', () => {
  beforeEach(() => vi.clearAllMocks());
  afterEach(() => cleanup());

  it('shows "Needs a quote" for the part and says the total leaves it out', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: reviewOrder() });
    renderOrderPage();
    const note = await screen.findByTestId('order-total-excludes-review');
    expect(note).toHaveTextContent(/aren't in this total yet/);
    const row = screen.getByText('fixture_crocodile_RapidTool.stl').closest('div.flex') as HTMLElement;
    expect(within(row.parentElement as HTMLElement).getByText('Needs a quote')).toBeInTheDocument();
  });

  it('says nothing once the quote is sent and every part is priced', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: reviewOrder({
      reviewStage: 'quote_sent', subtotal: 900, taxAmount: 162, totalAmount: 1102,
      items: [{ id: 'i1', fileName: 'fixture_crocodile_RapidTool.stl', quantity: 1, unitPrice: 900, totalPrice: 900 }],
    }) });
    renderOrderPage();
    await screen.findByText('fixture_crocodile_RapidTool.stl');
    expect(screen.queryByTestId('order-total-excludes-review')).not.toBeInTheDocument();
  });
});
