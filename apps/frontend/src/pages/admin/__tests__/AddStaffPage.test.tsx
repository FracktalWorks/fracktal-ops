import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const mockRegister = vi.fn();
vi.mock('@/lib/api', () => ({
  registerStaffUser: (...args: unknown[]) => mockRegister(...args),
  extractErrorMessage: (_e: unknown, fallback: string) => fallback,
}));
const mockToast = vi.fn();
vi.mock('@/hooks/use-toast', () => ({ toast: (...args: unknown[]) => mockToast(...args) }));

import AddStaffPage from '../AddStaffPage';
import { ProtectedRoute } from '@/components/auth/ProtectedRoute';
import { useStaffAuthStore } from '@/store/authStore';

const tokenFor = (sub: string) => `x.${btoa(JSON.stringify({ sub, exp: 9_999_999_999 }))}.x`;

function fill(label: RegExp, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

describe('Add staff (#497)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockRegister.mockResolvedValue({
      message: 'Internal registration successful',
      user: { id: 'n1', name: 'New Teammate', email: 'new@fracktal.in', role: 'internal' },
    });
  });
  afterEach(() => {
    cleanup();
    useStaffAuthStore.getState().logout();
  });

  it('creates an account without a phone and leaves the admin signed in as themself', async () => {
    useStaffAuthStore.getState().setCredentials(tokenFor('admin-1'),
      { id: 'admin-1', name: 'Admin', email: 'admin@fracktal.in', role: 'admin' });
    render(<MemoryRouter><AddStaffPage /></MemoryRouter>);

    fill(/full name/i, 'New Teammate');
    fill(/^email/i, 'new@fracktal.in');
    fill(/^password/i, 'a-long-password');
    fill(/confirm password/i, 'a-long-password');
    fireEvent.click(screen.getByRole('button', { name: /create internal account/i }));

    await waitFor(() => expect(mockRegister).toHaveBeenCalledTimes(1));
    expect(mockRegister.mock.calls[0][0]).toMatchObject({
      name: 'New Teammate', email: 'new@fracktal.in', role: 'internal', phone: undefined,
    });
    await waitFor(() => expect(mockToast).toHaveBeenCalled());
    expect(useStaffAuthStore.getState().user?.id).toBe('admin-1');
  });

  it('does not submit when the passwords differ', () => {
    render(<MemoryRouter><AddStaffPage /></MemoryRouter>);
    fill(/full name/i, 'New Teammate');
    fill(/^email/i, 'new@fracktal.in');
    fill(/^password/i, 'a-long-password');
    fill(/confirm password/i, 'something-else');
    fireEvent.click(screen.getByRole('button', { name: /create internal account/i }));

    expect(mockRegister).not.toHaveBeenCalled();
  });

  it('sends internal staff away from the page', () => {
    useStaffAuthStore.getState().setCredentials(tokenFor('staff-1'),
      { id: 'staff-1', name: 'Staff', email: 'staff@fracktal.in', role: 'internal' });
    render(
      <MemoryRouter initialEntries={['/dashboard/staff/new']}>
        <Routes>
          <Route path="/dashboard" element={<p>dashboard home</p>} />
          <Route path="/dashboard/staff/new"
            element={<ProtectedRoute allowedRoles={['admin']}><AddStaffPage /></ProtectedRoute>} />
        </Routes>
      </MemoryRouter>,
    );

    expect(screen.getByText('dashboard home')).toBeTruthy();
    expect(screen.queryByText('Add staff')).toBeNull();
  });
});
