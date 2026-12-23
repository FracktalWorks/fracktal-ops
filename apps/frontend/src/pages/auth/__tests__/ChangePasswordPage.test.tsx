import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Routes, Route } from 'react-router-dom';

const changePassword = vi.fn();
vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>();
  return { ...actual, changePassword: (...a: unknown[]) => changePassword(...a) };
});

import ChangePasswordPage from '../ChangePasswordPage';
import { useCustomerAuthStore, useStaffAuthStore } from '@/store/authStore';

const STAFF = { id: 's1', name: 'Asha', email: 'asha@fracktal.in', role: 'internal' };

function renderAt(portal: 'customer' | 'staff', path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/account/password" element={<ChangePasswordPage portal="customer" />} />
        <Route path="/dashboard/account/password" element={<ChangePasswordPage portal="staff" />} />
        <Route path="/dashboard" element={<p>Staff home</p>} />
        <Route path="/login" element={<p>Customer login</p>} />
        <Route path="/staff/login" element={<p>Staff login</p>} />
      </Routes>
    </MemoryRouter>,
  );
  void portal;
}

async function fill(user: ReturnType<typeof userEvent.setup>, current: string, next: string, confirm: string) {
  await user.type(screen.getByLabelText('Current password'), current);
  await user.type(screen.getByLabelText(/New password/), next);
  await user.type(screen.getByLabelText('Repeat the new password'), confirm);
  await user.click(screen.getByRole('button', { name: 'Change password' }));
}

describe('Change password (launch)', { timeout: 20000 }, () => {
  beforeEach(() => {
    changePassword.mockReset();
    useStaffAuthStore.setState({ isAuthenticated: true, token: 'old-staff-token', user: STAFF } as never);
    useCustomerAuthStore.setState({ isAuthenticated: false, token: null, user: null } as never);
  });

  it('sends a signed-out visitor to the right login page', () => {
    renderAt('customer', '/account/password');
    expect(screen.getByText('Customer login')).toBeInTheDocument();
  });

  it('refuses a short or mismatched new password without asking the server', async () => {
    const user = userEvent.setup();
    renderAt('staff', '/dashboard/account/password');
    await fill(user, 'old-password-1', 'short', 'short');
    expect(screen.getByRole('alert')).toHaveTextContent('at least 8 characters');
    await user.clear(screen.getByLabelText(/New password/));
    await user.clear(screen.getByLabelText('Repeat the new password'));
    await user.type(screen.getByLabelText(/New password/), 'new-password-2');
    await user.type(screen.getByLabelText('Repeat the new password'), 'new-password-3');
    await user.click(screen.getByRole('button', { name: 'Change password' }));
    expect(screen.getByRole('alert')).toHaveTextContent("don't match");
    expect(changePassword).not.toHaveBeenCalled();
  });

  it('stores the fresh login for this portal and goes back', async () => {
    const user = userEvent.setup();
    changePassword.mockResolvedValueOnce({ access_token: 'new-staff-token', token_type: 'bearer', user: STAFF });
    renderAt('staff', '/dashboard/account/password');
    await fill(user, 'old-password-1', 'new-password-2', 'new-password-2');
    expect(await screen.findByText('Staff home')).toBeInTheDocument();
    expect(changePassword).toHaveBeenCalledWith({ currentPassword: 'old-password-1', newPassword: 'new-password-2' });
    expect(useStaffAuthStore.getState().token).toBe('new-staff-token');
    expect(useCustomerAuthStore.getState().token).toBeFalsy();
  });

  it("shows the server's reason, e.g. a wrong current password", async () => {
    const user = userEvent.setup();
    changePassword.mockRejectedValueOnce(Object.assign(new Error('x'), {
      response: { status: 400, data: { detail: 'Your current password is not right.' } },
    }));
    renderAt('staff', '/dashboard/account/password');
    await fill(user, 'wrong-password', 'new-password-2', 'new-password-2');
    expect(await screen.findByRole('alert')).toHaveTextContent('Your current password is not right.');
    expect(useStaffAuthStore.getState().token).toBe('old-staff-token');
  });
});
