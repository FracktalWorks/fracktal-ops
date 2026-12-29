// A quote email's link carries a `claim` code (Metorite 1567). Signed in with
// the address the quote was sent to, the quote page sends it to the backend
// once, and the account owns the quote from then on. The code is read once,
// dropped from the address bar (like a reset link's token), and kept in this
// tab only until the claim is made, so it survives signing in or creating an
// account, on the page or on /login and /register.
import { getAuthHeaders } from '@/lib/api';
import type { components } from '@/types/api-schema';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';
const STORAGE_KEY = 'fracktal-quote-claim';

interface PendingClaim {
  quoteId: string;
  token: string;
}

function readPending(): PendingClaim | null {
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : null;
    return parsed && typeof parsed.quoteId === 'string' && typeof parsed.token === 'string' ? parsed : null;
  } catch {
    return null;
  }
}

/** Remove `claim` from the address bar, so the code doesn't stay in the
 *  browser history or reach error reports and referrers. */
export function stripClaimFromAddressBar(): void {
  const url = new URL(window.location.href);
  if (!url.searchParams.has('claim')) return;
  url.searchParams.delete('claim');
  window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`);
}

/** The claim code for this quote: the one in the link (`fromLink`), kept for
 *  later, or one kept from before the person signed in. */
export function takeQuoteClaim(quoteId: string | undefined, fromLink: string | null): string | null {
  if (!quoteId) return null;
  if (fromLink) {
    try {
      window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify({ quoteId, token: fromLink }));
    } catch {
      // Storage off: the code still works on this page, just not across a reload.
    }
    return fromLink;
  }
  const pending = readPending();
  return pending && pending.quoteId === quoteId ? pending.token : null;
}

export function forgetQuoteClaim(): void {
  try {
    window.sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // Nothing kept.
  }
}

export class QuoteClaimError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

/** POST /api/quotes/groups/{id}/claim. Throws QuoteClaimError with the
 *  server's message when the claim is refused. */
export async function claimQuote(quoteId: string, token: string): Promise<void> {
  const res = await fetch(`${BACKEND}/api/quotes/groups/${encodeURIComponent(quoteId)}/claim`, {
    method: 'POST',
    headers: { ...getAuthHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify({ token } satisfies components['schemas']['QuoteClaimRequest']),
  });
  if (res.ok) return;
  const body = await res.json().catch(() => ({}));
  const detail = typeof body?.detail === 'string' ? body.detail : '';
  throw new QuoteClaimError(detail || "We couldn't link this quote to your account. Try again in a minute.", res.status);
}

/** A refused claim that won't work on a retry: a bad or old link (400), or
 *  an account with another address (403). Anything else may. */
export function isFinalClaimError(err: unknown): boolean {
  return err instanceof QuoteClaimError && (err.status === 400 || err.status === 403 || err.status === 404);
}

/** Where to return after signing in: only a customer quote page, so `next`
 *  can't send anyone off the site or somewhere unexpected. */
export function quoteReturnPath(next: string | null | undefined): string | null {
  return next && /^\/quote\/[A-Za-z0-9-]+$/.test(next) ? next : null;
}

/** The sign-in page for someone on `pathname`, coming back to it if it is a
 *  quote page. */
export function signInPathFrom(pathname: string, page: '/login' | '/register' = '/login'): string {
  const next = quoteReturnPath(pathname);
  return next ? `${page}?next=${encodeURIComponent(next)}` : page;
}
