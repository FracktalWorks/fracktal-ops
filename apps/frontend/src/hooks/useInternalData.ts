// Query hooks for the internal portal's operational data (quotes/orders/
// projects) — same react-query layer useReferenceData.ts already sets up
// for reference data, extended here to the list/detail pages that were
// previously doing raw fetch()+useState with zero caching (every page
// mount re-fetched from scratch, and InternalDashboard/InternalQuotesList
// independently fetched the identical quotes list; InternalDashboard/
// InternalOrdersList likewise duplicated the orders list). Found live
// 2026-08-19.
//
// staleTime is much shorter than useReferenceData.ts's 5min (operational
// data changes far more often than materials/machines/processes), but
// still real: it caches across page navigations within that window and
// lets Dashboard/QuotesList/OrdersList share one fetch instead of three.
// react-query v5's default refetchOnWindowFocus (true) provides the
// "refresh" half of the strategy for free — tabbing back to a stale page
// re-syncs automatically.
import { useQuery, useQueryClient, type UseQueryResult } from '@tanstack/react-query';
import { getAuthHeaders } from '@/lib/api';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';
const STALE_TIME = 30 * 1000; // 30 seconds

async function fetchJson(path: string) {
  const res = await fetch(`${BACKEND}${path}`, { headers: getAuthHeaders() });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

export const INTERNAL_QUERY_KEYS = {
  quotes: ['internal', 'quotes'] as const,
  quote: (id: string) => ['internal', 'quote', id] as const,
  quoteGroup: (id: string) => ['internal', 'quote-group', id] as const,
  orders: ['internal', 'orders'] as const,
  awaitingCheckoutOrders: ['internal', 'orders', 'awaiting-checkout'] as const,
  order: (id: string) => ['internal', 'order', id] as const,
};

// ── Quotes ───────────────────────────────────────────────────────────────
export function useQuotesQuery(includeSelfServeDrafts = false): UseQueryResult<any[]> {
  return useQuery({
    queryKey: [...INTERNAL_QUERY_KEYS.quotes, includeSelfServeDrafts],
    queryFn: async () => {
      const data = await fetchJson(`/api/quotes/?limit=200&includeSelfServeDrafts=${includeSelfServeDrafts}`);
      return data.quotes || [];
    },
    staleTime: STALE_TIME,
  });
}

// The quote a line belongs to, totalled exactly as the customer's quote page
// totals it (GET /api/quotes/groups/{id}: for an order, its delivery cost and
// GST on the subtotal). A line with no group is addressed by its own id.
export interface QuoteGroupTotals {
  items: { id: string }[];
  subtotal: number;
  taxAmount: number;
  shippingPrice: number;
  total?: number;
}

export function useQuoteGroupQuery(groupId: string | undefined): UseQueryResult<QuoteGroupTotals> {
  return useQuery({
    queryKey: INTERNAL_QUERY_KEYS.quoteGroup(groupId || ''),
    queryFn: () => fetchJson(`/api/quotes/groups/${groupId}`),
    staleTime: STALE_TIME,
    enabled: !!groupId,
  });
}

export function useQuoteDetailQuery(id: string | undefined): UseQueryResult<any> {
  return useQuery({
    queryKey: INTERNAL_QUERY_KEYS.quote(id || ''),
    queryFn: () => fetchJson(`/api/quotes/${id}`),
    staleTime: STALE_TIME,
    enabled: !!id,
  });
}

// ── Orders ───────────────────────────────────────────────────────────────
// The default list excludes 'model_confirmed' (pre-checkout) server-side;
// useAwaitingCheckoutOrdersQuery fetches exactly those.
export function useOrdersQuery(): UseQueryResult<any[]> {
  return useQuery({
    queryKey: INTERNAL_QUERY_KEYS.orders,
    queryFn: async () => {
      const data = await fetchJson('/api/customers/orders/all?limit=200');
      return data.orders || [];
    },
    staleTime: STALE_TIME,
  });
}

export function useAwaitingCheckoutOrdersQuery(enabled = true): UseQueryResult<any[]> {
  return useQuery({
    queryKey: INTERNAL_QUERY_KEYS.awaitingCheckoutOrders,
    queryFn: async () => {
      const data = await fetchJson('/api/customers/orders/all?status_filter=model_confirmed&limit=200');
      return data.orders || [];
    },
    staleTime: STALE_TIME,
    enabled,
  });
}

export function useOrderDetailQuery(id: string | undefined): UseQueryResult<any> {
  return useQuery({
    queryKey: INTERNAL_QUERY_KEYS.order(id || ''),
    queryFn: () => fetchJson(`/api/customers/orders/${id}`),
    staleTime: STALE_TIME,
    enabled: !!id,
  });
}

// ── Invalidation helpers — call after a mutation instead of re-fetching
// the record manually. Invalidating both the detail key AND the parent
// list key keeps e.g. InternalOrdersList's status column in sync after a
// status update made from InternalOrderDetail, without either page
// needing to know about the other.
export function useInvalidateInternalData() {
  const queryClient = useQueryClient();
  return {
    invalidateQuotes: () => queryClient.invalidateQueries({ queryKey: INTERNAL_QUERY_KEYS.quotes }),
    invalidateQuote: (id: string) => queryClient.invalidateQueries({ queryKey: INTERNAL_QUERY_KEYS.quote(id) }),
    invalidateQuoteGroup: (id: string) => queryClient.invalidateQueries({ queryKey: INTERNAL_QUERY_KEYS.quoteGroup(id) }),
    invalidateOrders: () => queryClient.invalidateQueries({ queryKey: INTERNAL_QUERY_KEYS.orders }),
    invalidateOrder: (id: string) => queryClient.invalidateQueries({ queryKey: INTERNAL_QUERY_KEYS.order(id) }),
  };
}
