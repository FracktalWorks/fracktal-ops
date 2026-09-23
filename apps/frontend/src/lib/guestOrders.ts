/**
 * Tracks the real backend order IDs a guest (unauthenticated) browser has
 * actually placed, so GET /api/customers/orders/all can scope anonymous
 * requests to "orders this browser knows about" instead of returning every
 * order in the system. Logged-in users don't need this — the backend scopes
 * them by userId from their JWT instead.
 */

const STORAGE_KEY = 'fracktal-guest-order-ids';
const MAX_TRACKED = 50;

export function addGuestOrderId(orderId: string): void {
  if (!orderId) return;
  try {
    const ids = getGuestOrderIds();
    const next = [orderId, ...ids.filter((id) => id !== orderId)].slice(0, MAX_TRACKED);
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  } catch {
    // sessionStorage unavailable (private browsing, quota) — non-fatal, the
    // order still succeeded server-side, the guest just won't see it in
    // their local order list this session.
  }
}

export function getGuestOrderIds(): string[] {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((id) => typeof id === 'string') : [];
  } catch {
    return [];
  }
}

/** Query-string fragment for GET .../orders/all — empty string if nothing tracked. */
export function guestOrderIdsQueryParam(): string {
  const ids = getGuestOrderIds();
  return ids.length ? `&ids=${ids.join(',')}` : '';
}
