import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { getBreadcrumbs, TopNavbar } from '@/components/layout/TopNavbar';

vi.mock('@/components/ui/theme-toggle', () => ({
  ThemeToggle: () => <button type="button" aria-label="Toggle theme" />,
}));

describe('TopNavbar — Breadcrumb navigation safety (Issue #166)', () => {
  it('routes Home to /dashboard when inside the internal/admin dashboard', () => {
    const crumbs = getBreadcrumbs('/dashboard');
    expect(crumbs).toEqual([
      { label: 'Home', path: '/dashboard' },
    ]);
  });

  it('routes Home to /dashboard for nested internal portal pages like /dashboard/quotes', () => {
    const crumbs = getBreadcrumbs('/dashboard/quotes');
    expect(crumbs).toEqual([
      { label: 'Home', path: '/dashboard' },
      { label: 'All Quotes', path: '/dashboard/quotes' },
    ]);
  });

  it('includes intermediate parent section and routes Home to /dashboard for deep detail routes like /dashboard/orders/ord-123', () => {
    const crumbs = getBreadcrumbs('/dashboard/orders/ord-123');
    expect(crumbs).toEqual([
      { label: 'Home', path: '/dashboard' },
      { label: 'Orders', path: '/dashboard/orders' },
      { label: 'Order', path: '/dashboard/orders/ord-123' },
    ]);
  });

  it('names a quote detail page "Quote" under All Quotes, not its raw UUID (#628)', () => {
    const id = 'cf47d9f1-d02d-4f87-85b1-164aee70993f';
    const crumbs = getBreadcrumbs(`/dashboard/quote/${id}`);
    expect(crumbs).toEqual([
      { label: 'Home', path: '/dashboard' },
      { label: 'All Quotes', path: '/dashboard/quotes' },
      { label: 'Quote', path: `/dashboard/quote/${id}` },
    ]);
  });

  it('names an order detail page "Order", not its raw UUID (#628)', () => {
    const id = '1a181e7a-ea60-4c1e-9d2b-7f0e5c3b2a11';
    const crumbs = getBreadcrumbs(`/dashboard/orders/${id}`);
    expect(crumbs.map((c) => c.label)).toEqual(['Home', 'Orders', 'Order']);
    expect(crumbs.some((c) => c.label.includes(id))).toBe(false);
  });

  it('keeps named pages under the same sections, e.g. New Quote (#628)', () => {
    expect(getBreadcrumbs('/dashboard/quote/new').map((c) => c.label)).toEqual(['Home', 'New Quote']);
    expect(getBreadcrumbs('/dashboard/staff/new').map((c) => c.label)).toEqual(['Home', 'Add staff']);
  });

  it('routes Home to / for customer portal root', () => {
    const crumbs = getBreadcrumbs('/');
    expect(crumbs).toEqual([
      { label: 'Home', path: '/' },
    ]);
  });

  it('routes Home to / for customer portal sub-pages like /quotes', () => {
    const crumbs = getBreadcrumbs('/quotes');
    expect(crumbs).toEqual([
      { label: 'Home', path: '/' },
      { label: 'My Quotes', path: '/quotes' },
    ]);
  });

  // #623 removed a dead bell placeholder; #307 wires a real one in its place.
  it('renders the working notification bell, not the old dead placeholder (#623, #307)', () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={['/dashboard']}>
          <TopNavbar />
        </MemoryRouter>
      </QueryClientProvider>
    );
    expect(screen.getAllByRole('button', { name: 'Open notifications' })).toHaveLength(1);
  });
});
