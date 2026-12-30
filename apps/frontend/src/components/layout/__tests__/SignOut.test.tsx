// Metorite 1574: Sign out in either portal tells the backend (POST
// /auth/logout, for the activity log) without waiting for it: the session is
// cleared at once even when that request fails or never answers. A session
// that merely expires is not a sign-out and sends nothing.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const notifySpy = vi.fn();
vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>();
  return {
    ...actual,
    // The real helper runs; the spy only counts calls.
    notifyServerLogout: (token: string | null | undefined) => {
      notifySpy(token);
      return actual.notifyServerLogout(token);
    },
  };
});

import { CustomerLayout } from '../CustomerLayout';
import { DashboardLayout } from '../DashboardLayout';
import { useCustomerAuthStore, useStaffAuthStore } from '@/store/authStore';

function sessionToken(sub: string): string {
  const b64 = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, '');
  return `${b64({ alg: 'HS256' })}.${b64({ sub, exp: Math.floor(Date.now() / 1000) + 3600 })}.sig`;
}

type Mode = 'rejects' | 'hangs';
let logoutMode: Mode = 'rejects';

function logoutCalls(): [string, RequestInit | undefined][] {
  return (window.fetch as any).mock.calls.filter((c: [string]) => String(c[0]).endsWith('/auth/logout'));
}

beforeEach(() => {
  notifySpy.mockClear();
  sessionStorage.clear();
  useCustomerAuthStore.getState().logout();
  useStaffAuthStore.getState().logout();
  window.fetch = vi.fn((url: RequestInfo | URL) => {
    if (String(url).endsWith('/auth/logout')) {
      return logoutMode === 'rejects' ? Promise.reject(new TypeError('Failed to fetch')) : new Promise<Response>(() => {});
    }
    return Promise.resolve(new Response(JSON.stringify({ orders: [] }), { status: 200 }));
  }) as unknown as typeof fetch;
});

afterEach(() => {
  vi.restoreAllMocks();
});

function renderCustomer() {
  window.history.replaceState(null, '', '/projects');
  return render(
    <MemoryRouter initialEntries={['/projects']}>
      <Routes>
        <Route element={<CustomerLayout />}>
          <Route path="/projects" element={<p>Projects</p>} />
          <Route path="/" element={<p>Home page</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

function renderStaff() {
  window.history.replaceState(null, '', '/dashboard');
  return render(
    <MemoryRouter initialEntries={['/dashboard']}>
      <Routes>
        <Route path="/dashboard" element={<DashboardLayout />}>
          <Route index element={<p>Dashboard</p>} />
        </Route>
        <Route path="/staff/login" element={<p>Staff sign in</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe.each<Mode>(['rejects', 'hangs'])('Sign out when the logout request %s', (mode) => {
  beforeEach(() => {
    logoutMode = mode;
  });

  it('customer portal: tells the server once, then clears the session at once', async () => {
    const token = sessionToken('c1');
    useCustomerAuthStore.getState().setCredentials(token, { id: 'c1', name: 'Asha', email: 'asha@example.com', role: 'customer' });
    renderCustomer();

    await userEvent.click(await screen.findByTitle('Sign out'));

    expect(notifySpy).toHaveBeenCalledTimes(1);
    expect(notifySpy).toHaveBeenCalledWith(token);
    expect(useCustomerAuthStore.getState().token).toBeNull();
    expect(useCustomerAuthStore.getState().isAuthenticated).toBe(false);
    expect(await screen.findByText('Home page')).toBeInTheDocument();
    const [call] = logoutCalls();
    expect(call[1]?.method).toBe('POST');
    expect(call[1]?.keepalive).toBe(true);
    expect((call[1]?.headers as Record<string, string>).Authorization).toBe(`Bearer ${token}`);
  });

  it('staff dashboard: tells the server once, then clears the session at once', async () => {
    const token = sessionToken('s1');
    useStaffAuthStore.getState().setCredentials(token, { id: 's1', name: 'Ravi', email: 'ravi@example.com', role: 'internal' });
    renderStaff();

    await userEvent.click(await screen.findByTitle('Sign out'));

    expect(notifySpy).toHaveBeenCalledTimes(1);
    expect(notifySpy).toHaveBeenCalledWith(token);
    expect(useStaffAuthStore.getState().token).toBeNull();
    expect(await screen.findByText('Staff sign in')).toBeInTheDocument();
    expect(logoutCalls()).toHaveLength(1);
  });
});

describe('An expired session', () => {
  it('is not a sign-out: nothing is sent', async () => {
    useCustomerAuthStore.getState().setCredentials(sessionToken('c1'), { id: 'c1', name: 'Asha', email: 'a@example.com' });
    useStaffAuthStore.getState().setCredentials(sessionToken('s1'), { id: 's1', name: 'Ravi', email: 'r@example.com', role: 'internal' });
    renderStaff();
    act(() => {
      useCustomerAuthStore.getState().expireSession();
      useStaffAuthStore.getState().expireSession();
    });
    expect(useStaffAuthStore.getState().token).toBeNull();
    expect(notifySpy).not.toHaveBeenCalled();
    expect(logoutCalls()).toHaveLength(0);
  });
});
