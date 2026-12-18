import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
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
      { label: 'ord-123', path: '/dashboard/orders/ord-123' },
    ]);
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
      <MemoryRouter initialEntries={['/dashboard']}>
        <TopNavbar />
      </MemoryRouter>
    );
    expect(screen.getAllByRole('button', { name: 'Open notifications' })).toHaveLength(1);
  });
});
