import { describe, it, expect, beforeEach } from 'vitest';
import {
  isTokenExpired,
  shouldClearCustomerWork,
  useCustomerAuthStore,
  useStaffAuthStore,
} from '../authStore';
import { useProjectStore } from '../projectStore';
import { getAuthHeaders } from '@/lib/api';

// 2026-10-23: a customer logged in more than 7 days earlier (the JWT
// lifetime) still saw their name in the sidebar, every request went out as a
// guest, and confirming an order bounced them to /login. The session now ends
// when the token expires, and the same customer's project survives it.

const nowSec = () => Math.floor(Date.now() / 1000);
const jwt = (exp: number) =>
  'header.' +
  btoa(JSON.stringify({ sub: 'u', role: 'customer', exp }))
    .replace(/=+$/, '')
    .replace(/\+/g, '-')
    .replace(/\//g, '_') +
  '.signature';

const alice = { id: 'alice', name: 'Alice', email: 'alice@example.com' };
const bob = { id: 'bob', name: 'Bob', email: 'bob@example.com' };
const PROJECTS = 'fracktal-projects';

describe('isTokenExpired', () => {
  it('reads the JWT exp, with a minute of margin', () => {
    expect(isTokenExpired(null)).toBe(false);
    expect(isTokenExpired(jwt(nowSec() + 3600))).toBe(false);
    expect(isTokenExpired(jwt(nowSec() + 30))).toBe(true);
    expect(isTokenExpired(jwt(nowSec() - 10))).toBe(true);
    expect(isTokenExpired('not-a-jwt')).toBe(true);
  });
});

describe('expired customer session', () => {
  beforeEach(() => {
    useCustomerAuthStore.getState().logout();
    useStaffAuthStore.getState().logout();
    localStorage.clear();
    sessionStorage.clear();
  });

  it('logs the customer out but keeps their saved work for the next login', () => {
    useCustomerAuthStore.getState().setCredentials(jwt(nowSec() + 3600), alice);
    localStorage.setItem(PROJECTS, '{"alice":"work"}');

    useCustomerAuthStore.getState().expireSession();

    const s = useCustomerAuthStore.getState();
    expect(s.isAuthenticated).toBe(false);
    expect(s.token).toBeNull();
    expect(s.expiredUserId).toBe('alice');
    expect(localStorage.getItem(PROJECTS)).toBeNull();
    expect(sessionStorage.getItem(PROJECTS)).toBe('{"alice":"work"}');

    useCustomerAuthStore.getState().setCredentials(jwt(nowSec() + 3600), alice);
    expect(localStorage.getItem(PROJECTS)).toBe('{"alice":"work"}');
    expect(useCustomerAuthStore.getState().expiredUserId).toBeNull();
  });

  it('does not hand the kept work to a different person', () => {
    useCustomerAuthStore.getState().setCredentials(jwt(nowSec() + 3600), alice);
    localStorage.setItem(PROJECTS, '{"alice":"work"}');
    useCustomerAuthStore.getState().expireSession();

    useCustomerAuthStore.getState().setCredentials(jwt(nowSec() + 3600), bob);

    // (The project store's reset then saves an empty state for Bob.)
    expect(localStorage.getItem(PROJECTS) ?? '').not.toContain('alice');
    expect(sessionStorage.getItem(PROJECTS)).toBeNull();
  });

  it('keeps the in-memory project on expiry, clears it on logout', () => {
    useCustomerAuthStore.getState().setCredentials(jwt(nowSec() + 3600), alice);
    useProjectStore.setState({ activeSessionProjectId: 'p1' });

    useCustomerAuthStore.getState().expireSession();
    expect(useProjectStore.getState().activeSessionProjectId).toBe('p1');

    useCustomerAuthStore.getState().setCredentials(jwt(nowSec() + 3600), alice);
    expect(useProjectStore.getState().activeSessionProjectId).toBe('p1');

    useCustomerAuthStore.getState().logout();
    expect(useProjectStore.getState().activeSessionProjectId).toBeNull();
  });

  it('a different person logging in after an expiry starts with no project', () => {
    useCustomerAuthStore.getState().setCredentials(jwt(nowSec() + 3600), alice);
    useProjectStore.setState({ activeSessionProjectId: 'p1' });
    useCustomerAuthStore.getState().expireSession();

    useCustomerAuthStore.getState().setCredentials(jwt(nowSec() + 3600), bob);

    expect(useProjectStore.getState().activeSessionProjectId).toBeNull();
  });

  it('ends the session when the browser reopens with an expired token', async () => {
    localStorage.setItem(
      'fracktal-auth-customer',
      JSON.stringify({
        state: { token: jwt(nowSec() - 3600), user: alice, isAuthenticated: true, expiredUserId: null },
        version: 0,
      }),
    );

    await useCustomerAuthStore.persist.rehydrate();

    expect(useCustomerAuthStore.getState().isAuthenticated).toBe(false);
    expect(useCustomerAuthStore.getState().expiredUserId).toBe('alice');
  });

  it('never sends an expired token, and ends that session', () => {
    useCustomerAuthStore.getState().setCredentials(jwt(nowSec() - 10), alice);

    expect(getAuthHeaders().Authorization).toBeUndefined();
    expect(useCustomerAuthStore.getState().isAuthenticated).toBe(false);
  });

  it('still sends a valid token', () => {
    const token = jwt(nowSec() + 3600);
    useCustomerAuthStore.getState().setCredentials(token, alice);

    expect(getAuthHeaders().Authorization).toBe(`Bearer ${token}`);
  });

  it('ends an expired staff session too', () => {
    useStaffAuthStore.getState().setCredentials(jwt(nowSec() - 10), { ...bob, role: 'internal' });

    getAuthHeaders();

    expect(useStaffAuthStore.getState().isAuthenticated).toBe(false);
  });
});

describe('shouldClearCustomerWork', () => {
  const out = { token: null, user: null, isAuthenticated: false, expiredUserId: null };
  const inAs = (u: typeof alice) => ({ token: 't', user: u, isAuthenticated: true, expiredUserId: null });
  const expired = { ...out, expiredUserId: 'alice' };

  it('clears on logout and when someone else logs in after an expiry', () => {
    expect(shouldClearCustomerWork(out, inAs(alice))).toBe(true);
    expect(shouldClearCustomerWork(inAs(bob), expired)).toBe(true);
  });

  it('keeps work on expiry and for the same customer logging back in', () => {
    expect(shouldClearCustomerWork(expired, inAs(alice))).toBe(false);
    expect(shouldClearCustomerWork(inAs(alice), expired)).toBe(false);
    expect(shouldClearCustomerWork(inAs(alice), out)).toBe(false);
  });
});
