import { create } from 'zustand';
import { persist } from 'zustand/middleware';

export interface User {
  id: string;
  name: string;
  email: string;
  phone?: string;
  company?: string;
  role?: string;
}

interface AuthState {
  token: string | null;
  user: User | null;
  isAuthenticated: boolean;
  // Set when the session ended because the token expired (not an explicit
  // logout): whose work is being kept for them until they log in again.
  expiredUserId: string | null;
}

interface AuthActions {
  setCredentials: (token: string, user: User) => void;
  /** Same session, new token: a password change ends every older token
   *  (#527), including the one in use, and the backend sends a replacement. */
  setToken: (token: string) => void;
  /** Same session, edited details (account page). Unlike setCredentials,
   *  never moves or clears the customer's saved work. */
  updateUser: (changes: Partial<User>) => void;
  logout: () => void;
  expireSession: () => void;
}

const CUSTOMER_KEY = 'fracktal-auth-customer';
// The customer's in-progress work: projects and the cart.
const WORK_KEYS = ['fracktal-projects', 'fracktal-customer-store'];

// Treat a token as expired a minute early, so a request never leaves with a
// token that expires before the backend checks it.
const EXPIRY_MARGIN_MS = 60_000;

/** True when `token` is a JWT past (or within a minute of) its `exp`, or
 *  can't be read at all. False for no token. */
export function isTokenExpired(token: string | null, now: number = Date.now()): boolean {
  if (!token) return false;
  try {
    const part = token.split('.')[1];
    const base64 = part.replace(/-/g, '+').replace(/_/g, '/');
    const exp = JSON.parse(atob(base64.padEnd(Math.ceil(base64.length / 4) * 4, '='))).exp;
    return typeof exp !== 'number' || exp * 1000 <= now + EXPIRY_MARGIN_MS;
  } catch {
    return true;
  }
}

/** Whether the customer's local work (projects, cart) must be wiped on this
 *  auth change: an explicit logout, or a DIFFERENT person logging in after
 *  the previous session expired. An expiry alone keeps the work, so the
 *  same customer finds their project again after logging back in. */
export function shouldClearCustomerWork(state: AuthState, prev: AuthState): boolean {
  if (prev.isAuthenticated && !state.isAuthenticated) return !state.expiredUserId;
  if (!prev.isAuthenticated && state.isAuthenticated && prev.expiredUserId) {
    return prev.expiredUserId !== state.user?.id;
  }
  return false;
}

/** On a customer login: if User B logs into a browser that User A left
 *  dirty, hard-clear A's saved work before any hydration, for a clean slate.
 *  Then carry the logged-out (guest) work over to the logged-in copy. */
function adoptGuestWork(expiredUserId: string | null, userId: string): void {
  if (expiredUserId && expiredUserId !== userId) {
    // Work kept from an expired session belongs to that person, not this one.
    WORK_KEYS.forEach((key) => sessionStorage.removeItem(key));
  }
  WORK_KEYS.forEach((key) => {
    localStorage.removeItem(key);
    const guest = sessionStorage.getItem(key);
    if (guest) {
      localStorage.setItem(key, guest);
      sessionStorage.removeItem(key);
    }
  });
}

/** On a customer session expiring: logged-out work lives in sessionStorage
 *  (hybridStorage), exactly where adoptGuestWork picks it up from. */
function keepWorkForNextLogin(): void {
  WORK_KEYS.forEach((key) => {
    const saved = localStorage.getItem(key);
    if (saved) sessionStorage.setItem(key, saved);
    localStorage.removeItem(key);
  });
}

// Customer and staff (internal+admin, which already share one merged
// dashboard) are separate portals on separate URL prefixes, but a single
// shared auth store meant logging into either one in ANY browser tab
// silently overwrote the same localStorage key every other open tab of
// this origin read from -- a customer mid-checkout in one tab would get
// bounced into the staff dashboard the moment a teammate logged into
// /dashboard in another tab, and vice versa. Two independently-persisted
// stores (distinct localStorage keys) let both sessions coexist. Found
// live 2026-08-18: a guest completed checkout, staff logged in and
// approved the quote in a second tab, and the first tab's "customer"
// view silently became the staff dashboard.
function createAuthStore(storageKey: string) {
  return create<AuthState & AuthActions>()(
    persist(
      (set, get) => ({
        token: null,
        user: null,
        isAuthenticated: false,
        expiredUserId: null,

        setCredentials: (token, user) => {
          if (storageKey === CUSTOMER_KEY) adoptGuestWork(get().expiredUserId, user.id);
          set({ token, user, isAuthenticated: true, expiredUserId: null });
        },
        setToken: (token) => {
          if (get().isAuthenticated) set({ token });
        },
        updateUser: (changes) => {
          const { user } = get();
          if (user) set({ user: { ...user, ...changes } });
        },
        logout: () => {
          set({ token: null, user: null, isAuthenticated: false, expiredUserId: null });
        },
        // The token ran out (7 days) or the backend rejected it. Until
        // 2026-10-23 nothing noticed: the sidebar kept showing the customer
        // as logged in while every request went out as a guest, and
        // confirming an order bounced them to /login for no visible reason.
        expireSession: () => {
          const { token, user } = get();
          if (!token) return;
          if (storageKey === CUSTOMER_KEY) keepWorkForNextLogin();
          set({ token: null, user: null, isAuthenticated: false, expiredUserId: user?.id ?? null });
        },
      }),
      {
        name: storageKey,
        // A browser left for a week reopens with an expired token: end the
        // session before any other store reads it.
        onRehydrateStorage: () => (state) => {
          if (state && isTokenExpired(state.token)) state.expireSession();
        },
      }
    )
  );
}

export const useCustomerAuthStore = createAuthStore(CUSTOMER_KEY);
export const useStaffAuthStore = createAuthStore('fracktal-auth-staff');

/** End whichever sessions have expired. Runs before every API request (see
 *  lib/api.ts), every minute, and when the tab comes back into view. */
export function expireStaleSessions(): void {
  for (const store of [useCustomerAuthStore, useStaffAuthStore]) {
    if (isTokenExpired(store.getState().token)) store.getState().expireSession();
  }
}

if (typeof window !== 'undefined') {
  window.setInterval(expireStaleSessions, 60_000);
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') expireStaleSessions();
  });
}
