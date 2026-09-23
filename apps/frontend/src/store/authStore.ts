import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { useCustomerJobStore } from './customerJobStore';
import { useProjectStore } from './projectStore';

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
}

interface AuthActions {
  setCredentials: (token: string, user: User) => void;
  logout: () => void;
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
      (set) => ({
        token: null,
        user: null,
        isAuthenticated: false,

        setCredentials: (token, user) => {
          // If User B logs into a browser that User A left dirty, we hard-clear
          // the target localStorage keys before any hydration happens to guarantee a clean slate.
          if (storageKey === 'fracktal-auth-customer') {
            localStorage.removeItem('fracktal-projects');
            localStorage.removeItem('fracktal-customer-store');
            
            // Also migrate any active guest session over to the logged-in state
            const guestProjects = sessionStorage.getItem('fracktal-projects');
            const guestCart = sessionStorage.getItem('fracktal-customer-store');
            
            if (guestProjects) {
              localStorage.setItem('fracktal-projects', guestProjects);
              sessionStorage.removeItem('fracktal-projects');
            }
            if (guestCart) {
              localStorage.setItem('fracktal-customer-store', guestCart);
              sessionStorage.removeItem('fracktal-customer-store');
            }
          }
          set({ token, user, isAuthenticated: true });
        },
        logout: () => {
          if (storageKey === 'fracktal-auth-customer') {
            useCustomerJobStore.getState().reset();
            useProjectStore.getState().reset();
          }
          set({ token: null, user: null, isAuthenticated: false });
        },
      }),
      {
        name: storageKey,
      }
    )
  );
}

export const useCustomerAuthStore = createAuthStore('fracktal-auth-customer');
export const useStaffAuthStore = createAuthStore('fracktal-auth-staff');
