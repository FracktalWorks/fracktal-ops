import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Routes, Route } from 'react-router-dom';

// Real error helpers, fake network calls.
const loginStaffUser = vi.fn();
const loginUser = vi.fn();
const startTotpSetup = vi.fn();
const enableTotp = vi.fn();
vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>();
  return {
    ...actual,
    loginStaffUser: (...a: unknown[]) => loginStaffUser(...a),
    loginUser: (...a: unknown[]) => loginUser(...a),
    startTotpSetup: (...a: unknown[]) => startTotpSetup(...a),
    enableTotp: (...a: unknown[]) => enableTotp(...a),
  };
});
vi.mock('qrcode', () => ({ default: { toDataURL: vi.fn(async () => 'data:image/png;base64,QR') } }));

import StaffLoginPage from '../StaffLoginPage';
import LoginPage from '../LoginPage';
import { useStaffAuthStore } from '@/store/authStore';

const ADMIN = { id: 'u1', name: 'Asha', email: 'asha@fracktal.in', role: 'admin' };

function apiError(status: number, detail: unknown) {
  return Object.assign(new Error('request failed'), { response: { status, data: { detail } } });
}

function renderPage() {
  render(
    <MemoryRouter initialEntries={['/staff/login']}>
      <Routes>
        <Route path="/staff/login" element={<StaffLoginPage />} />
        <Route path="/dashboard" element={<p>Dashboard home</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

async function submitPassword(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByPlaceholderText('you@fracktal.in'), ADMIN.email);
  await user.type(screen.getByPlaceholderText('••••••••'), 'a-long-password-1');
  await user.click(screen.getByRole('button', { name: /sign in/i }));
}

describe('Staff login two-factor steps (#527)', { timeout: 20000 }, () => {
  beforeEach(() => {
    loginStaffUser.mockReset();
    loginUser.mockReset();
    startTotpSetup.mockReset();
    enableTotp.mockReset();
    useStaffAuthStore.getState().logout?.();
  });

  it('asks for the code, then signs in with password and code together', async () => {
    const user = userEvent.setup();
    loginStaffUser
      .mockRejectedValueOnce(apiError(401, { code: 'totp_required', message: 'Enter the 6-digit code from your authenticator app.' }))
      .mockResolvedValueOnce({ access_token: 'session', token_type: 'bearer', user: ADMIN });
    renderPage();

    await submitPassword(user);
    expect(await screen.findByTestId('staff-login-code-step')).toBeInTheDocument();

    await user.type(screen.getByLabelText('6-digit code'), '123456');
    await user.click(screen.getByRole('button', { name: 'Verify' }));

    expect(await screen.findByText('Dashboard home')).toBeInTheDocument();
    expect(loginStaffUser).toHaveBeenLastCalledWith({ email: ADMIN.email, password: 'a-long-password-1', totpCode: '123456' });
    expect(useStaffAuthStore.getState().token).toBe('session');
  });

  it('shows a wrong code next to the field and stays on the code step', async () => {
    const user = userEvent.setup();
    loginStaffUser
      .mockRejectedValueOnce(apiError(401, { code: 'totp_required', message: 'Enter the code.' }))
      .mockRejectedValueOnce(apiError(401, { code: 'totp_invalid', message: "That code didn't work. Enter the newest code from your app." }));
    renderPage();

    await submitPassword(user);
    await user.type(await screen.findByLabelText('6-digit code'), '000000');
    await user.click(screen.getByRole('button', { name: 'Verify' }));

    expect(await screen.findByRole('alert')).toHaveTextContent("That code didn't work.");
    expect(screen.getByTestId('staff-login-code-step')).toBeInTheDocument();
    expect(useStaffAuthStore.getState().token).toBeFalsy();
  });

  it('walks an admin without it through setup, never storing the setup token', async () => {
    const user = userEvent.setup();
    loginStaffUser.mockRejectedValueOnce(apiError(401, {
      code: 'totp_setup_required', message: 'Set it up.', setupToken: 'setup-only',
    }));
    startTotpSetup.mockResolvedValueOnce({ secret: 'JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP', otpauthUri: 'otpauth://totp/x' });
    enableTotp.mockResolvedValueOnce({ access_token: 'session', token_type: 'bearer', user: ADMIN });
    renderPage();

    await submitPassword(user);
    expect(await screen.findByTestId('staff-login-setup-step')).toBeInTheDocument();
    expect(await screen.findByAltText('QR code for your authenticator app')).toBeInTheDocument();
    expect(screen.getByTestId('staff-login-setup-key')).toHaveTextContent('JBSW Y3DP EHPK 3PXP');
    expect(startTotpSetup).toHaveBeenCalledWith('setup-only');
    expect(useStaffAuthStore.getState().token).toBeFalsy();

    await user.type(screen.getByLabelText('6-digit code'), '654321');
    await user.click(screen.getByRole('button', { name: 'Turn on and sign in' }));

    expect(await screen.findByText('Dashboard home')).toBeInTheDocument();
    expect(enableTotp).toHaveBeenCalledWith('setup-only', '654321');
    expect(useStaffAuthStore.getState().token).toBe('session');
  });

  it('refuses a code that is not 6 digits without calling the server', async () => {
    const user = userEvent.setup();
    loginStaffUser.mockRejectedValueOnce(apiError(401, { code: 'totp_required', message: 'Enter the code.' }));
    renderPage();

    await submitPassword(user);
    await user.type(await screen.findByLabelText('6-digit code'), '12a3');
    await user.click(screen.getByRole('button', { name: 'Verify' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Enter the 6 digits your app shows.');
    expect(loginStaffUser).toHaveBeenCalledTimes(1);
  });

  it('a pasted code with a space keeps all 6 digits', async () => {
    const user = userEvent.setup();
    loginStaffUser.mockRejectedValueOnce(apiError(401, { code: 'totp_required', message: 'Enter the code.' }));
    renderPage();

    await submitPassword(user);
    const field = await screen.findByLabelText('6-digit code');
    await user.click(field);
    await user.paste('123 456');
    expect(field).toHaveValue('123456');
  });

  it('an admin on the customer login page is sent to Team Login', async () => {
    const user = userEvent.setup();
    loginUser.mockRejectedValueOnce(apiError(401, { code: 'totp_setup_required', message: 'Set it up.', setupToken: 't' }));
    render(
      <MemoryRouter initialEntries={['/login']}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/staff/login" element={<p>Team Login page</p>} />
        </Routes>
      </MemoryRouter>,
    );
    await user.type(screen.getByPlaceholderText(/@/), ADMIN.email);
    await user.type(screen.getByPlaceholderText('••••••••'), 'a-long-password-1');
    await user.click(screen.getByRole('button', { name: /sign in/i }));
    expect(await screen.findByText('Team Login page')).toBeInTheDocument();
  });

  it('a wrong password is still a plain error and no code step', async () => {
    const user = userEvent.setup();
    loginStaffUser.mockRejectedValueOnce(apiError(401, 'Invalid email or password'));
    renderPage();

    await submitPassword(user);
    await waitFor(() => expect(loginStaffUser).toHaveBeenCalledTimes(1));
    expect(screen.queryByTestId('staff-login-code-step')).not.toBeInTheDocument();
    expect(screen.getByPlaceholderText('••••••••')).toBeInTheDocument();
  });
});
