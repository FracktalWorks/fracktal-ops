import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Routes, Route } from 'react-router-dom';

// Real error helpers, fake network calls.
const requestPasswordReset = vi.fn();
const resetPassword = vi.fn();
vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>();
  return {
    ...actual,
    requestPasswordReset: (...a: unknown[]) => requestPasswordReset(...a),
    resetPassword: (...a: unknown[]) => resetPassword(...a),
  };
});
vi.mock('qrcode', () => ({ default: { toDataURL: vi.fn(async () => 'data:image/png;base64,QR') } }));

import ForgotPasswordPage from '../ForgotPasswordPage';
import ResetPasswordPage from '../ResetPasswordPage';
import LoginPage from '../LoginPage';
import StaffLoginPage from '../StaffLoginPage';

function apiError(status: number, detail: unknown) {
  return Object.assign(new Error('request failed'), { response: { status, data: { detail } } });
}

function renderAt(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/staff/login" element={<StaffLoginPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('Forgot password', { timeout: 20000 }, () => {
  beforeEach(() => requestPasswordReset.mockReset());

  it('shows the same confirmation whatever the server knows about the email', async () => {
    const shown: string[] = [];
    for (const [email, answer] of [
      ['asha@example.com', { message: 'If an account uses that email, we sent a link.' }],
      ['nobody@example.com', { message: 'anything else' }],
    ] as const) {
      requestPasswordReset.mockResolvedValueOnce(answer);
      const user = userEvent.setup();
      const { unmount } = render(
        <MemoryRouter initialEntries={['/forgot-password']}>
          <ForgotPasswordPage />
        </MemoryRouter>,
      );
      await user.type(screen.getByLabelText('Email address'), email);
      await user.click(screen.getByRole('button', { name: 'Send reset link' }));
      const status = await screen.findByRole('status');
      shown.push((status.textContent ?? '').replace(email, '<email>'));
      expect(requestPasswordReset).toHaveBeenLastCalledWith({ email });
      unmount();
    }
    expect(shown[0]).toBe(shown[1]);
    expect(shown[0]).toContain('The link works once, for 15 minutes.');
  });

  it("says what to do when the link can't be sent, e.g. too many requests", async () => {
    requestPasswordReset.mockRejectedValueOnce(apiError(429, 'Too many requests. Wait a minute, then try again.'));
    const user = userEvent.setup();
    renderAt('/forgot-password');
    await user.type(screen.getByLabelText('Email address'), 'asha@example.com');
    await user.click(screen.getByRole('button', { name: 'Send reset link' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Wait a minute');
    expect(screen.queryByText('Check your email')).not.toBeInTheDocument();
  });

  it('goes back to the sign-in page the person came from', () => {
    renderAt('/forgot-password?portal=staff');
    expect(screen.getByRole('link', { name: 'Back to sign in' })).toHaveAttribute('href', '/staff/login');
  });

  it('keeps a name on the button while the link is being sent', async () => {
    let finish: (v: unknown) => void = () => {};
    requestPasswordReset.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    const user = userEvent.setup();
    renderAt('/forgot-password');
    await user.type(screen.getByLabelText('Email address'), 'asha@example.com');
    await user.click(screen.getByRole('button', { name: 'Send reset link' }));
    expect(screen.getByRole('button', { name: 'Sending reset link…' })).toBeDisabled();
    finish({ message: 'sent' });
    expect(await screen.findByText('Check your email')).toBeInTheDocument();
  });

  it('tells staff without two-factor login to ask an admin, on the staff page only', () => {
    renderAt('/forgot-password?portal=staff');
    expect(screen.getByText('Staff without two-factor login: ask an admin to help you sign in.')).toBeInTheDocument();
  });

  it('shows customers nothing about staff accounts', () => {
    renderAt('/forgot-password');
    expect(screen.queryByText(/Staff without two-factor login/)).not.toBeInTheDocument();
  });

  it('goes back to the customer sign-in page by default', () => {
    renderAt('/forgot-password');
    expect(screen.getByRole('link', { name: 'Back to sign in' })).toHaveAttribute('href', '/login');
  });
});

describe('Reset password', { timeout: 20000 }, () => {
  beforeEach(() => {
    resetPassword.mockReset();
    window.history.replaceState(null, '', '/reset-password?token=tok-123');
  });

  async function fill(user: ReturnType<typeof userEvent.setup>, password: string, confirm: string) {
    await user.type(screen.getByLabelText(/New password/), password);
    await user.type(screen.getByLabelText('Repeat the new password'), confirm);
    await user.click(screen.getByRole('button', { name: 'Set new password' }));
  }

  it('drops the token from the address bar but still uses it', async () => {
    resetPassword.mockResolvedValueOnce({ message: 'ok', signIn: 'customer' });
    const user = userEvent.setup();
    renderAt('/reset-password?token=tok-123');
    expect(window.location.search).toBe('');
    expect(window.location.pathname).toBe('/reset-password');
    await fill(user, 'new-password-2', 'new-password-2');
    expect(resetPassword).toHaveBeenCalledWith({ token: 'tok-123', password: 'new-password-2' });
  });

  it('uses autocomplete for a new password on both boxes', () => {
    renderAt('/reset-password?token=tok-123');
    expect(screen.getByLabelText(/New password/)).toHaveAttribute('autocomplete', 'new-password');
    expect(screen.getByLabelText('Repeat the new password')).toHaveAttribute('autocomplete', 'new-password');
  });

  it('refuses a short or mismatched password without asking the server', async () => {
    const user = userEvent.setup();
    renderAt('/reset-password?token=tok-123');
    await fill(user, 'short', 'short');
    expect(screen.getByRole('alert')).toHaveTextContent('at least 8 characters');
    await user.clear(screen.getByLabelText(/New password/));
    await user.clear(screen.getByLabelText('Repeat the new password'));
    await fill(user, 'new-password-2', 'new-password-3');
    expect(screen.getByRole('alert')).toHaveTextContent("don't match");
    expect(resetPassword).not.toHaveBeenCalled();
  });

  it('sends staff to the staff sign-in page', async () => {
    resetPassword.mockResolvedValueOnce({ message: 'ok', signIn: 'staff' });
    const user = userEvent.setup();
    renderAt('/reset-password?token=tok-123');
    await fill(user, 'new-password-2', 'new-password-2');
    expect(await screen.findByRole('heading', { name: 'Staff sign-in' })).toBeInTheDocument();
  });

  it('sends customers to the customer sign-in page', async () => {
    resetPassword.mockResolvedValueOnce({ message: 'ok', signIn: 'customer' });
    const user = userEvent.setup();
    renderAt('/reset-password?token=tok-123');
    await fill(user, 'new-password-2', 'new-password-2');
    expect(await screen.findByRole('heading', { name: 'Sign in to your account' })).toBeInTheDocument();
  });

  it('offers a new link when this one has expired or was used', async () => {
    resetPassword.mockRejectedValueOnce(apiError(400, 'This reset link has expired or was already used. Ask for a new one.'));
    const user = userEvent.setup();
    renderAt('/reset-password?token=tok-123');
    await fill(user, 'new-password-2', 'new-password-2');
    expect(await screen.findByRole('alert')).toHaveTextContent('expired or was already used');
    expect(screen.getByRole('link', { name: 'Send a new reset link' })).toHaveAttribute('href', '/forgot-password');
  });

  it('keeps a name on the button while the password is being set', async () => {
    let finish: (v: unknown) => void = () => {};
    resetPassword.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    const user = userEvent.setup();
    renderAt('/reset-password?token=tok-123');
    await fill(user, 'new-password-2', 'new-password-2');
    expect(screen.getByRole('button', { name: 'Setting new password…' })).toBeDisabled();
    finish({ message: 'ok', signIn: 'customer' });
    expect(await screen.findByRole('heading', { name: 'Sign in to your account' })).toBeInTheDocument();
  });

  it('says the link is incomplete when it has no token', () => {
    window.history.replaceState(null, '', '/reset-password');
    renderAt('/reset-password');
    expect(screen.getByRole('alert')).toHaveTextContent('incomplete');
    expect(screen.queryByRole('button', { name: 'Set new password' })).not.toBeInTheDocument();
  });
});

describe('Sign-in pages', () => {
  it('link the customer sign-in page to the reset', () => {
    renderAt('/login');
    expect(screen.getByRole('link', { name: 'Forgot your password?' })).toHaveAttribute('href', '/forgot-password');
  });

  it('link the staff sign-in page to the reset', () => {
    renderAt('/staff/login');
    expect(screen.getByRole('link', { name: 'Forgot your password?' })).toHaveAttribute('href', '/forgot-password?portal=staff');
  });
});
