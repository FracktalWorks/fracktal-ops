import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';

const get = vi.fn(async (url: string, _cfg?: unknown) => ({
  data: url.endsWith('unread-count') ? { count: 2 } : { items: [], nextCursor: null },
}));
vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>();
  return { ...actual, apiClient: { ...actual.apiClient, get: (url: string, cfg?: unknown) => get(url, cfg) } };
});

import { useNotifications } from '../useNotifications';
import { useCustomerAuthStore, useStaffAuthStore } from '@/store/authStore';

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

// #466 review: apiClient sends the session of the page's portal, so the bell
// must only poll when that portal is signed in.
describe('useNotifications polls only for the current portal', () => {
  beforeEach(() => {
    get.mockClear();
    useStaffAuthStore.setState({ isAuthenticated: true, token: 'staff-token' } as never);
    useCustomerAuthStore.setState({ isAuthenticated: false, token: null } as never);
  });
  afterEach(() => window.history.pushState({}, '', '/'));

  it('a staff member on a customer page makes no requests and gets no bell', async () => {
    window.history.pushState({}, '', '/');
    const { result } = renderHook(() => useNotifications(), { wrapper });
    expect(result.current.isAuthenticated).toBe(false);
    await new Promise((r) => setTimeout(r, 50));
    expect(get).not.toHaveBeenCalled();
  });

  it('the same staff member on the dashboard gets their notifications', async () => {
    window.history.pushState({}, '', '/dashboard');
    const { result } = renderHook(() => useNotifications(), { wrapper });
    expect(result.current.isAuthenticated).toBe(true);
    await waitFor(() => expect(get).toHaveBeenCalledWith('/notifications/unread-count', undefined));
  });

  it('a signed-in customer on a customer page gets theirs', async () => {
    useStaffAuthStore.setState({ isAuthenticated: false, token: null } as never);
    useCustomerAuthStore.setState({ isAuthenticated: true, token: 'customer-token' } as never);
    window.history.pushState({}, '', '/orders');
    const { result } = renderHook(() => useNotifications(), { wrapper });
    expect(result.current.isAuthenticated).toBe(true);
    await waitFor(() => expect(get).toHaveBeenCalled());
  });
});
