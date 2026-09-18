import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { RootRoute } from '../RootRoute';
import { useStaffAuthStore } from '@/store/authStore';

// RootRoute renders the real CustomerHomePage when there's no staff
// session — stub it out here so this test stays focused on the
// redirect decision itself, not CustomerHomePage's own behavior
// (that page already has its own dedicated test suite).
vi.mock('@/pages/customer/CustomerHomePage', () => ({
  default: () => <div data-testid="customer-home-page">customer home</div>,
}));

describe('RootRoute — staff session guard on "/" (found during the API surface audit, 2026-09-12)', () => {
  beforeEach(() => {
    useStaffAuthStore.setState({ token: null, user: null, isAuthenticated: false });
  });

  function renderAt(initialPath: string) {
    return render(
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route path="/" element={<RootRoute />} />
          <Route path="/dashboard" element={<div data-testid="dashboard-page">dashboard</div>} />
        </Routes>
      </MemoryRouter>,
    );
  }

  it('renders the customer home page when no staff session exists (guest/customer)', () => {
    renderAt('/');
    expect(screen.getByTestId('customer-home-page')).toBeInTheDocument();
  });

  it('redirects to /dashboard for a logged-in internal session', () => {
    useStaffAuthStore.setState({
      token: 'fake-token',
      isAuthenticated: true,
      user: { id: '1', name: 'Internal User', email: 'i@fracktal.in', role: 'internal' },
    });
    renderAt('/');
    expect(screen.getByTestId('dashboard-page')).toBeInTheDocument();
    expect(screen.queryByTestId('customer-home-page')).not.toBeInTheDocument();
  });

  it('redirects to /dashboard for a logged-in admin session', () => {
    useStaffAuthStore.setState({
      token: 'fake-token',
      isAuthenticated: true,
      user: { id: '2', name: 'Admin User', email: 'a@fracktal.in', role: 'admin' },
    });
    renderAt('/');
    expect(screen.getByTestId('dashboard-page')).toBeInTheDocument();
  });

  it('does not redirect a logged-in customer session — only internal/admin', () => {
    useStaffAuthStore.setState({
      token: 'fake-token',
      isAuthenticated: true,
      user: { id: '3', name: 'Customer User', email: 'c@example.com', role: 'customer' },
    });
    renderAt('/');
    expect(screen.getByTestId('customer-home-page')).toBeInTheDocument();
  });
});
