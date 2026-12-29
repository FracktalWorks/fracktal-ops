import "@testing-library/jest-dom/vitest";
import { vi } from "vitest";

// Mock ResizeObserver
globalThis.ResizeObserver = class ResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
};

// Mock matchMedia
Object.defineProperty(window, "matchMedia", {
  writable: true,
  value: vi.fn().mockImplementation((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  })),
});

// Mock URL object methods for blob/STL handling
if (typeof window.URL.createObjectURL === "undefined") {
  Object.defineProperty(window.URL, "createObjectURL", {
    value: vi.fn(() => "blob:fake-url"),
    configurable: true,
    writable: true,
  });
}
if (typeof window.URL.revokeObjectURL === "undefined") {
  Object.defineProperty(window.URL, "revokeObjectURL", {
    value: vi.fn(),
    configurable: true,
    writable: true,
  });
}

// Mock localStorage for Node 22+ compatibility with jsdom — several stores
// (customerJobStore, adminStore, projectStore) use zustand's `persist`
// middleware, which reads/writes localStorage on every test render.
class LocalStorageMock {
  private store: Record<string, string> = {};

  clear() {
    this.store = {};
  }

  getItem(key: string) {
    return this.store[key] || null;
  }

  setItem(key: string, value: string) {
    this.store[key] = String(value);
  }

  removeItem(key: string) {
    delete this.store[key];
  }

  get length() {
    return Object.keys(this.store).length;
  }

  key(index: number) {
    const keys = Object.keys(this.store);
    return keys[index] || null;
  }
}

const mockLS = new LocalStorageMock();
Object.defineProperty(globalThis, "localStorage", { value: mockLS, writable: true, configurable: true });
Object.defineProperty(window, "localStorage", { value: mockLS, writable: true, configurable: true });

const mockSS = new LocalStorageMock();
Object.defineProperty(globalThis, "sessionStorage", { value: mockSS, writable: true, configurable: true });
Object.defineProperty(window, "sessionStorage", { value: mockSS, writable: true, configurable: true });

// Review before payment is the product default, but most page tests were
// written for instant payment. Set globalThis.__reviewBeforePayment = true in
// a test to exercise the review flow (lib/checkoutMode.ts).
// Online payment (off in production while payments are paused) is ON here, so
// the Pay flows tests cover stay as they were; a test of the paused state sets
// globalThis.__onlinePayments = false.
vi.mock("@/lib/checkoutMode", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/checkoutMode")>();
  return {
    ...actual,
    useReviewBeforePayment: () => Boolean((globalThis as any).__reviewBeforePayment),
    fetchReviewBeforePayment: async () => Boolean((globalThis as any).__reviewBeforePayment),
    useOnlinePayments: () => (globalThis as { __onlinePayments?: boolean }).__onlinePayments ?? true,
  };
});
