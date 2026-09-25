import { createJSONStorage, StateStorage } from 'zustand/middleware';
import { useCustomerAuthStore } from './authStore';

const customHybridStorage: StateStorage = {
  getItem: (name) => {
    const isAuth = useCustomerAuthStore.getState().isAuthenticated;
    return isAuth ? localStorage.getItem(name) : sessionStorage.getItem(name);
  },
  setItem: (name, value) => {
    const isAuth = useCustomerAuthStore.getState().isAuthenticated;
    if (isAuth) {
      localStorage.setItem(name, value);
    } else {
      sessionStorage.setItem(name, value);
    }
  },
  removeItem: (name) => {
    // When removing, clear both to be safe
    localStorage.removeItem(name);
    sessionStorage.removeItem(name);
  },
};

export const hybridStorage = createJSONStorage(() => customHybridStorage);
