import { describe, it, expect } from 'vitest';
import { getBreadcrumbs } from '@/components/layout/TopNavbar';

describe('TopNavbar — Breadcrumb navigation safety (Issue #166)', () => {
  it('routes Home to /dashboard when inside the internal/admin dashboard', () => {
    const crumbs = getBreadcrumbs('/dashboard');
    expect(crumbs).toEqual([
      { label: 'Home', path: '/dashboard' },
    ]);
  });

  it('routes Home to /dashboard for nested internal portal pages like /dashboard/projects', () => {
    const crumbs = getBreadcrumbs('/dashboard/projects');
    expect(crumbs).toEqual([
      { label: 'Home', path: '/dashboard' },
      { label: 'Projects', path: '/dashboard/projects' },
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
});
