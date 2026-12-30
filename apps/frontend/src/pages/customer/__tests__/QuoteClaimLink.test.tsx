// Metorite 1567: a quote email's link carries a `claim` code. The quote page
// drops it from the address bar, keeps it through signing in or creating an
// account (on the page, or on /login and /register), and sends it to the
// backend once, after sign-in, before loading the quote.
import { StrictMode } from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const loginUser = vi.fn();
const registerUser = vi.fn();
vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>();
  return {
    ...actual,
    loginUser: (...a: unknown[]) => loginUser(...a),
    registerUser: (...a: unknown[]) => registerUser(...a),
  };
});
vi.mock('@/lib/razorpay', () => ({ openRazorpayCheckout: vi.fn(), pollForOrderPaid: vi.fn() }));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));

import QuoteDetailPage from '../QuoteDetailPage';
import LoginPage from '@/pages/auth/LoginPage';
import RegisterPage from '@/pages/auth/RegisterPage';
import { useCustomerAuthStore, useStaffAuthStore } from '@/store/authStore';

const CODE = 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJnMSJ9.c2lnbmF0dXJl';

function sessionToken(): string {
  const b64 = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, '');
  return `${b64({ alg: 'HS256' })}.${b64({ sub: 'u1', exp: Math.floor(Date.now() / 1000) + 3600 })}.sig`;
}
const ACCOUNT = { id: 'u1', name: 'Asha', email: 'asha@example.com', role: 'customer' };

const group = {
  id: 'g1', status: 'sent', subtotal: 1000, taxAmount: 180, shippingPrice: 0, createdAt: '2026-12-01T00:00:00Z',
  items: [{ id: 'q1', status: 'sent', quantity: 1, calculatedPrice: 1000, taxAmount: 180, shippingPrice: 0,
            fileName: 'bracket.stl', createdAt: '2026-12-01T00:00:00Z' }],
};

type Call = [string, RequestInit | undefined];
let claimStatus = 200;
let claimDetail = '';

function claimCalls(): Call[] {
  return (window.fetch as any).mock.calls.filter((c: Call) => String(c[0]).endsWith('/claim'));
}
function groupGets(): Call[] {
  return (window.fetch as any).mock.calls.filter((c: Call) => /\/api\/quotes\/groups\/g1$/.test(String(c[0])));
}

async function quoteShown() {
  expect((await screen.findAllByText('bracket.stl', {}, { timeout: 5000 })).length).toBeGreaterThan(0);
}

function renderAt(path: string, { strict = false } = {}) {
  // The address bar the page strips is the browser's own (window.location).
  window.history.replaceState(null, '', path);
  const tree = (
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/quote/:id" element={<QuoteDetailPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/" element={<p>Home</p>} />
      </Routes>
    </MemoryRouter>
  );
  return render(strict ? <StrictMode>{tree}</StrictMode> : tree);
}

beforeEach(() => {
  sessionStorage.clear();
  useCustomerAuthStore.getState().logout();
  useStaffAuthStore.getState().logout();
  claimStatus = 200;
  claimDetail = '';
  loginUser.mockReset().mockResolvedValue({ access_token: sessionToken(), user: ACCOUNT });
  registerUser.mockReset().mockResolvedValue({ access_token: sessionToken(), user: ACCOUNT });
  window.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    if (String(url).endsWith('/claim')) {
      return { ok: claimStatus === 200, status: claimStatus,
               json: async () => (claimStatus === 200 ? { quoteId: 'g1', claimed: true } : { detail: claimDetail }) };
    }
    if (!useCustomerAuthStore.getState().token) return { ok: false, status: 401, json: async () => ({}) };
    return { ok: true, status: 200, json: async () => group };
  }) as any;
});

afterEach(() => {
  window.history.replaceState(null, '', '/');
});

describe('a quote email link with a claim code', { timeout: 20000 }, () => {
  it('drops the code from the address bar and keeps the rest', async () => {
    renderAt(`/quote/g1?claim=${CODE}&utm=email`);
    await screen.findByText('Sign in to see your quote');
    expect(window.location.pathname).toBe('/quote/g1');
    expect(window.location.search).toBe('?utm=email');
    expect(window.location.href).not.toContain(CODE);
  });

  it('keeps the code through signing in on the page, then claims once and loads the quote', async () => {
    const user = userEvent.setup();
    renderAt(`/quote/g1?claim=${CODE}`);
    await user.click(await screen.findByRole('button', { name: 'Sign in' }));
    expect(claimCalls()).toHaveLength(0); // never before sign-in

    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByPlaceholderText('you@example.com'), ACCOUNT.email);
    await user.type(within(dialog).getByPlaceholderText('••••••••'), 'password-1');
    await user.click(within(dialog).getAllByRole('button', { name: /sign in/i }).at(-1)!);

    await quoteShown();
    expect(claimCalls()).toHaveLength(1);
    const [url, init] = claimCalls()[0];
    expect(url).toContain('/api/quotes/groups/g1/claim');
    expect(init?.method).toBe('POST');
    expect(JSON.parse(String(init?.body))).toEqual({ token: CODE });
    expect((init?.headers as Record<string, string>).Authorization).toMatch(/^Bearer /);
    // The claim is made before the quote is loaded.
    const calls = (window.fetch as any).mock.calls.map((c: Call) => String(c[0]));
    expect(calls.findIndex((u: string) => u.endsWith('/claim'))).toBeLessThan(
      calls.findIndex((u: string) => /\/groups\/g1$/.test(u)),
    );
    expect(sessionStorage.length).toBe(0); // used, so not kept
  });

  it('keeps the code through creating an account on the page', async () => {
    const user = userEvent.setup();
    renderAt(`/quote/g1?claim=${CODE}`);
    await user.click(await screen.findByRole('button', { name: 'Create an account' }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByPlaceholderText('John Doe'), 'Asha');
    await user.type(within(dialog).getByPlaceholderText('you@example.com'), ACCOUNT.email);
    for (const field of within(dialog).getAllByPlaceholderText('••••••••')) await user.type(field, 'password-1');
    await user.click(within(dialog).getAllByRole('button', { name: /create account/i }).at(-1)!);

    await quoteShown();
    expect(registerUser).toHaveBeenCalledTimes(1);
    expect(claimCalls()).toHaveLength(1);
    expect(JSON.parse(String(claimCalls()[0][1]?.body))).toEqual({ token: CODE });
  });

  it('keeps the code through /login and comes back to the quote', async () => {
    const user = userEvent.setup();
    const first = renderAt(`/quote/g1?claim=${CODE}`);
    await screen.findByText('Sign in to see your quote');
    first.unmount(); // the person goes to the sign-in page (CustomerLayout: /login?next=/quote/g1)

    renderAt('/login?next=%2Fquote%2Fg1');
    expect(window.location.href).not.toContain(CODE);
    await user.type(screen.getByPlaceholderText('you@example.com'), ACCOUNT.email);
    await user.type(screen.getByPlaceholderText('••••••••'), 'password-1');
    await user.click(screen.getByRole('button', { name: /sign in/i }));

    await quoteShown();
    expect(claimCalls()).toHaveLength(1);
    expect(JSON.parse(String(claimCalls()[0][1]?.body))).toEqual({ token: CODE });
  });

  it('keeps the code through /register, reached from /login', async () => {
    const user = userEvent.setup();
    const first = renderAt(`/quote/g1?claim=${CODE}`);
    await screen.findByText('Sign in to see your quote');
    first.unmount();

    renderAt('/login?next=%2Fquote%2Fg1');
    await user.click(screen.getByRole('link', { name: /create a new account/i }));
    await user.type(await screen.findByPlaceholderText('you@example.com'), ACCOUNT.email);
    const name = screen.getAllByRole('textbox')[0];
    await user.type(name, 'Asha');
    for (const field of screen.getAllByPlaceholderText('••••••••')) await user.type(field, 'password-1');
    await user.click(screen.getByRole('button', { name: /create account/i }));

    await quoteShown();
    expect(claimCalls()).toHaveLength(1);
  });

  it('claims once when already signed in, even under StrictMode, and not again on reload', async () => {
    useCustomerAuthStore.getState().setCredentials(sessionToken(), ACCOUNT as any);
    const first = renderAt(`/quote/g1?claim=${CODE}`, { strict: true });
    await quoteShown();
    expect(claimCalls()).toHaveLength(1);
    first.unmount();

    renderAt('/quote/g1');
    await quoteShown();
    expect(claimCalls()).toHaveLength(1);
    expect(groupGets().length).toBeGreaterThanOrEqual(2);
  });

  it('never claims without a code, and never sends a code to another quote', async () => {
    useCustomerAuthStore.getState().setCredentials(sessionToken(), ACCOUNT as any);
    const first = renderAt(`/quote/g2?claim=${CODE}`);
    await waitFor(() => expect(claimCalls()).toHaveLength(1));
    first.unmount();
    (window.fetch as any).mockClear();

    renderAt('/quote/g1');
    await quoteShown();
    expect(claimCalls()).toHaveLength(0);
  });

  it('shows why a refused claim failed, and drops a code that will never work', async () => {
    useCustomerAuthStore.getState().setCredentials(sessionToken(), ACCOUNT as any);
    claimStatus = 403;
    claimDetail = 'This quote was sent to a different email address. Sign in with the address the quote email was sent to.';
    window.fetch = vi.fn(async (url: string) => {
      if (String(url).endsWith('/claim')) return { ok: false, status: 403, json: async () => ({ detail: claimDetail }) };
      return { ok: false, status: 403, json: async () => ({}) };
    }) as any;
    renderAt(`/quote/g1?claim=${CODE}`);
    expect(await screen.findByText(claimDetail)).toBeInTheDocument();
    expect(sessionStorage.length).toBe(0);
  });
});
