import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/lib/api', () => ({ getAuthHeaders: () => ({ Authorization: 'Bearer t' }) }));

import { FollowUpsPanel } from '../FollowUpsPanel';

const items = [
  { kind: 'quote_sent', orderId: 'o1', orderNumber: 'FW-1', href: '/dashboard/orders/o1',
    customer: { name: 'Asha', company: 'Acme', email: 'asha@acme.in', phone: '9800000000' },
    total: 2360, waitingSince: '2026-12-07T06:30:00Z', businessDaysWaiting: 5, needsFollowUp: true,
    quoteExpiresAt: '2026-12-01T00:00:00Z', quoteExpired: true },
  { kind: 'accepted_unpaid', orderId: 'o2', orderNumber: 'FW-2', orderStatus: 'pending_payment', href: '/dashboard/orders/o2',
    customer: { name: 'Ravi', email: 'ravi@x.in' }, total: 1180, waitingSince: '2026-12-11T06:30:00Z',
    businessDaysWaiting: 1, needsFollowUp: false, quoteExpiresAt: null, quoteExpired: false },
  { kind: 'standalone_quote', quoteId: 'g9', href: '/dashboard/quote/q9', parts: 2,
    customer: { name: 'Meera' }, total: null, waitingSince: '2026-12-14T06:30:00Z',
    businessDaysWaiting: 0, needsFollowUp: false, quoteExpiresAt: null, quoteExpired: false },
];

let response: any;

function renderPanel(limit?: number) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter><FollowUpsPanel limit={limit} /></MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Waiting on customer (#592)', () => {
  beforeEach(() => {
    response = { items, thresholdBusinessDays: 3, needsFollowUp: 1 };
    window.fetch = vi.fn(async () => ({ ok: true, json: async () => response })) as any;
  });

  it('lists each customer with the next step, contact, wait and value', async () => {
    renderPanel();
    expect(await screen.findByText('Waiting on customer')).toBeInTheDocument();
    expect(screen.getByText(/1 needs a follow-up: no reply in 3\+ business days/)).toBeInTheDocument();
    expect(window.fetch).toHaveBeenCalledWith(expect.stringMatching(/\/api\/internal\/follow-ups\/$/), expect.anything());

    const rows = screen.getAllByTestId('follow-up-row');
    expect(rows).toHaveLength(3);
    const first = within(rows[0]);
    expect(first.getByRole('link', { name: 'Acme' })).toHaveAttribute('href', '/dashboard/orders/o1');
    expect(first.getByText('Accept or reject our quote')).toBeInTheDocument();
    expect(first.getByText('Quote expired')).toBeInTheDocument();
    expect(first.getByTestId('follow-up-wait')).toHaveTextContent('Follow up · 5 business days');
    expect(first.getByRole('link', { name: /asha@acme\.in/ })).toHaveAttribute('href', 'mailto:asha@acme.in');
    expect(first.getByText('₹2,360.00')).toBeInTheDocument();

    const second = within(rows[1]);
    expect(second.getByText('Finish paying (checkout started)')).toBeInTheDocument();
    expect(second.getByTestId('follow-up-wait')).toHaveTextContent(/^1 business day$/);

    const third = within(rows[2]);
    expect(third.getByText('Reply to our quote')).toBeInTheDocument();
    expect(third.getByTestId('follow-up-wait')).toHaveTextContent('Today');
    expect(third.getByText('—')).toBeInTheDocument();
  });

  it('shows the most urgent first and says how many are hidden', async () => {
    renderPanel(2);
    expect(await screen.findAllByTestId('follow-up-row')).toHaveLength(2);
    expect(screen.getByText('Showing the 2 most urgent of 3.')).toBeInTheDocument();
  });

  it('stays out of the way when nothing is waiting', async () => {
    response = { items: [], thresholdBusinessDays: 3, needsFollowUp: 0 };
    renderPanel();
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByTestId('follow-ups')).toBeNull();
  });
});
