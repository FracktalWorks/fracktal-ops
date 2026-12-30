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
import { useInfiniteQuery, useQuery, useQueryClient, type UseQueryResult } from '@tanstack/react-query';
import { getAuthHeaders } from '@/lib/api';
import { auditQueryString, type AuditPage, type ChangeHistoryFilters } from '@/lib/changeHistory';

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
  orders: ['internal', 'orders'] as const,
  needsQuoteOrders: ['internal', 'orders', 'needs-quote'] as const,
  awaitingCheckoutOrders: ['internal', 'orders', 'awaiting-checkout'] as const,
  // Under 'orders', so invalidateOrders refreshes it too.
  workQueueOrders: ['internal', 'orders', 'work-queue'] as const,
  order: (id: string) => ['internal', 'order', id] as const,
  followUps: ['internal', 'follow-ups'] as const,
  changeHistory: ['internal', 'change-history'] as const,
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

export function useQuoteDetailQuery(id: string | undefined): UseQueryResult<any> {
  return useQuery({
    queryKey: INTERNAL_QUERY_KEYS.quote(id || ''),
    queryFn: () => fetchJson(`/api/quotes/${id}`),
    staleTime: STALE_TIME,
    enabled: !!id,
  });
}

// Every part of one staff quote (all lines saved by one POST /api/quotes/)
// with the quote's totals as the server computes them. Keyed under `quotes`
// so invalidateQuotes() refreshes it with the list.
export function useQuoteGroupQuery(groupId: string | null | undefined): UseQueryResult<any> {
  return useQuery({
    queryKey: [...INTERNAL_QUERY_KEYS.quotes, 'group', groupId || ''],
    queryFn: () => fetchJson(`/api/quotes/groups/${groupId}`),
    staleTime: STALE_TIME,
    enabled: !!groupId,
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

// Every open order (placed through shipped), for the Today page. Asking by
// status keeps delivered and cancelled orders from crowding open ones out of
// the row limit; `total` says whether even this was cut short.
export const OPEN_ORDER_STATUSES = [
  'placed', 'confirmed', 'quote_approved', 'pending_payment', 'paid',
  'in_production', 'quality_check', 'ready', 'shipped',
] as const;
export const WORK_QUEUE_LIMIT = 500;

export function useWorkQueueOrdersQuery(): UseQueryResult<{ orders: any[]; total: number }> {
  return useQuery({
    queryKey: INTERNAL_QUERY_KEYS.workQueueOrders,
    queryFn: async () => {
      const data = await fetchJson(
        `/api/customers/orders/all?status_filter=${OPEN_ORDER_STATUSES.join(',')}&limit=${WORK_QUEUE_LIMIT}`,
      );
      return { orders: data.orders || [], total: typeof data.total === 'number' ? data.total : (data.orders || []).length };
    },
    staleTime: STALE_TIME,
  });
}

export function useNeedsQuoteOrdersQuery(enabled = true): UseQueryResult<any[]> {
  return useQuery({
    queryKey: INTERNAL_QUERY_KEYS.needsQuoteOrders,
    queryFn: async () => {
      const data = await fetchJson('/api/customers/orders/needs-quote');
      return data.orders || [];
    },
    enabled,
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

// ── Follow-ups (#592) ─────────────────────────────────────────────────────
// Everything waiting on the customer: a quote we sent, or an accepted order
// not yet paid. needsFollowUp after N business days (server setting, 3).
export interface FollowUp {
  kind: 'quote_sent' | 'standalone_quote' | 'accepted_unpaid';
  orderId?: string;
  orderNumber?: string;
  orderStatus?: string;
  quoteId?: string;
  parts?: number;
  href: string;
  customer: { name?: string | null; company?: string | null; email?: string | null; phone?: string | null } | null;
  total: number | null;
  waitingSince: string | null;
  businessDaysWaiting: number;
  needsFollowUp: boolean;
  quoteExpiresAt: string | null;
  quoteExpired: boolean;
}

export interface FollowUps {
  items: FollowUp[];
  thresholdBusinessDays: number;
  needsFollowUp: number;
  /** A query hit the server's row cap: the oldest entries may be missing. */
  truncated: boolean;
}

export function useFollowUpsQuery(): UseQueryResult<FollowUps> {
  return useQuery({
    queryKey: INTERNAL_QUERY_KEYS.followUps,
    queryFn: () => fetchJson('/api/internal/follow-ups/'),
    staleTime: STALE_TIME,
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
  // The dashboard's follow-up list is built from orders and quotes (#597), so
  // any change to either refreshes it too (#603): a recorded payment or a
  // sent quote must leave "Waiting on customer" at once, not after 30 s.
  const invalidateFollowUps = () => queryClient.invalidateQueries({ queryKey: INTERNAL_QUERY_KEYS.followUps });
  const invalidateNeedsQuoteOrders = () => queryClient.invalidateQueries({ queryKey: INTERNAL_QUERY_KEYS.needsQuoteOrders });
  return {
    invalidateQuotes: () => Promise.all([
      queryClient.invalidateQueries({ queryKey: INTERNAL_QUERY_KEYS.quotes }),
      invalidateNeedsQuoteOrders(),
      invalidateFollowUps(),
    ]),
    invalidateQuote: (id: string) => queryClient.invalidateQueries({ queryKey: INTERNAL_QUERY_KEYS.quote(id) }),
    invalidateOrders: () => Promise.all([
      queryClient.invalidateQueries({ queryKey: INTERNAL_QUERY_KEYS.orders }),
      invalidateNeedsQuoteOrders(),
      invalidateFollowUps(),
    ]),
    invalidateOrder: (id: string) => queryClient.invalidateQueries({ queryKey: INTERNAL_QUERY_KEYS.order(id) }),
    invalidateFollowUps,
    invalidateNeedsQuoteOrders,
  };
}

// ── Change history (#611) ────────────────────────────────────────────────
// Server-paged: each page is up to 50 changes; nextCursor fetches older ones.
export function useChangeHistoryQuery(filters: ChangeHistoryFilters, enabled = true) {
  return useInfiniteQuery({
    enabled,
    queryKey: [...INTERNAL_QUERY_KEYS.changeHistory, filters],
    queryFn: ({ pageParam }): Promise<AuditPage> =>
      fetchJson(`/api/internal/engine/audit?${auditQueryString(filters, pageParam)}`),
    initialPageParam: null as string | null,
    getNextPageParam: (last: AuditPage) => last.nextCursor ?? undefined,
    staleTime: STALE_TIME,
  });
}
