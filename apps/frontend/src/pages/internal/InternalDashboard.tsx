import { useMemo } from 'react';
import { Link } from 'react-router-dom';
import {
  LayoutDashboard,
  FileText,
  Clock,
  Package,
  Plus,
  ArrowRight,
  IndianRupee,
  Loader2,
  TrendingUp,
  CheckCircle,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { FollowUpsPanel } from '@/components/internal/FollowUpsPanel';
import { ReviewStageBadge } from '@/components/internal/ReviewStageBadge';
import { useQuotesQuery, useOrdersQuery, useNeedsQuoteOrdersQuery } from '@/hooks/useInternalData';
import type { OrderItem } from '@/types/internal';
import {
  awaitingCustomer,
  buildNeedsQuoteRows,
  filterNeedsQuoteOrders,
  groupQuoteLines,
  REVIEW_STAGES,
  type QuoteLine,
  type QuoteRow,
} from '@/lib/quoteRows';
import { formatINR } from '@/lib/money';

interface Order {
  id: string;
  orderNumber: string;
  status: string;
  reviewStage?: string | null;
  totalAmount: number;
  placedAt: string;
  customer: { name: string; company?: string } | null;
  billingName?: string | null;
  items: OrderItem[];
}

const orderStatusColors: Record<string, string> = {
  model_confirmed: 'bg-muted text-muted-foreground',
  placed: 'bg-amber-500/10 text-amber-700 dark:text-amber-500',
  quote_approved: 'bg-teal-500/10 text-teal-500',
  confirmed: 'bg-blue-500/10 text-blue-500',
  in_production: 'bg-cyan-500/10 text-cyan-500',
  quality_check: 'bg-purple-500/10 text-purple-500',
  ready: 'bg-success/10 text-success',
  shipped: 'bg-indigo-500/10 text-indigo-500',
  delivered: 'bg-success/10 text-success',
  pending_payment: 'bg-amber-500/10 text-amber-700 dark:text-amber-500',
  paid: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-500',
  cancelled: 'bg-muted text-muted-foreground',
  refunded: 'bg-muted text-muted-foreground',
};

export default function InternalDashboard() {
  // Shares its cache with InternalQuotesList/InternalOrdersList (same
  // query keys, see useInternalData.ts) — navigating between Dashboard and
  // either list page no longer re-fetches the identical 200-row list.
  const { data: quotesData, isLoading: quotesLoading } = useQuotesQuery();
  const { data: ordersData, isLoading: ordersLoading } = useOrdersQuery();
  const { data: needsQuoteOrdersData, isLoading: needsQuoteLoading } = useNeedsQuoteOrdersQuery();
  const quoteLines = (quotesData || []) as QuoteLine[];
  const orders = (ordersData || []) as Order[];
  const loading = quotesLoading || ordersLoading || needsQuoteLoading;

  // Requests, the same rows as All Quotes (lib/quoteRows.ts).
  const requests = useMemo(() => groupQuoteLines(quoteLines), [quoteLines]);
  // Quotes already sent and waiting on the customer. Pipeline value sums only
  // these because unquoted orders do not have a staff-sent quote total yet.
  const awaitingCustomerQuotes = useMemo(() => awaitingCustomer(requests), [requests]);
  const pipelineValue = awaitingCustomerQuotes.reduce((sum, r) => sum + r.total, 0);
  // model_confirmed (pre-checkout) is already excluded server-side from the
  // default orders list; filtered here too so it never counts as active.
  // Finished or abandoned orders (delivered, cancelled, refunded) aren't active either.
  // Nor is a submitted order still in the quote loop: it's a quote, in All
  // Quotes, until the customer accepts (#433).
  const activeOrders = orders.filter(
    (o) => !o.reviewStage && !['delivered', 'cancelled', 'refunded', 'model_confirmed'].includes(o.status)
  );
  // Submitted orders waiting on us (same canonical helpers as All Quotes).
  const needsQuote = useMemo(
    () => filterNeedsQuoteOrders(needsQuoteOrdersData ?? orders),
    [needsQuoteOrdersData, orders]
  );
  const needsQuoteRows = useMemo(
    () => buildNeedsQuoteRows(needsQuoteOrdersData ?? orders, requests),
    [needsQuoteOrdersData, orders, requests]
  );
  // Combined pending quotes = orders needing our quote + quotes awaiting customer reply.
  // Deduplicated by row.key so an order can never be counted twice.
  const pendingQuotes = useMemo(() => {
    const seen = new Set<string>();
    const combined: QuoteRow[] = [];
    for (const row of [...needsQuoteRows, ...awaitingCustomerQuotes]) {
      if (seen.has(row.key)) continue;
      seen.add(row.key);
      combined.push(row);
    }
    return combined;
  }, [needsQuoteRows, awaitingCustomerQuotes]);
  const weekAgo = Date.now() - 7 * 24 * 60 * 60 * 1000;
  // Quotes sent this week: one per request, not one per part.
  const quotesThisWeek = requests.filter(
    (r) => r.lines.some((l) => l.sentAt && new Date(l.sentAt).getTime() >= weekAgo)
  ).length;

  return (
    <>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div className="animate-fade-in">
            <div className="flex items-center gap-3 mb-1">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl gradient-primary shadow-glow">
                <LayoutDashboard className="h-5 w-5 text-primary-foreground" />
              </div>
              <h1 className="text-3xl font-bold text-foreground">Internal Dashboard</h1>
            </div>
            <p className="text-muted-foreground ml-[52px]">
              Sales & BD workflow management
            </p>
          </div>
          <Link to="/dashboard/quote/new" className="btn-primary group">
            <Plus className="h-4 w-4" />
            New Quote
            <ArrowRight className="h-4 w-4 opacity-0 -ml-2 group-hover:opacity-100 group-hover:ml-0 transition-all" />
          </Link>
        </div>

        {!loading && needsQuote.length > 0 && (
          <Link
            to="/dashboard/quotes?filter=needs_quote"
            data-testid="needs-quote-banner"
            className="card-industrial flex items-center justify-between gap-4 border-amber-500/30 bg-amber-500/5 p-4 hover:bg-amber-500/10 transition-colors"
          >
            <span className="text-sm font-semibold text-foreground">
              {needsQuote.length} submitted order{needsQuote.length === 1 ? '' : 's'} need{needsQuote.length === 1 ? 's' : ''} a quote
            </span>
            <span className="text-sm text-primary flex items-center gap-1">Open <ArrowRight className="h-4 w-4" /></span>
          </Link>
        )}

        {loading ? (
          <div className="flex items-center justify-center py-16">
            <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
          </div>
        ) : (
          <>
            {/* Stats */}
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <Link
                to={needsQuoteRows.length > 0 ? '/dashboard/quotes?filter=needs_quote' : '/dashboard/quotes'}
                data-testid="dashboard-pending-quotes-card"
                className="card-industrial p-5 animate-fade-in bg-gradient-to-br from-card via-card to-amber-500/5 relative overflow-hidden hover:border-amber-500/40 transition-colors"
              >
                <div className="absolute -right-4 -top-4 w-24 h-24 bg-amber-500/10 rounded-full blur-2xl pointer-events-none"></div>
                <div className="flex items-start justify-between">
                  <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-amber-500/10 text-amber-700 dark:text-amber-500">
                    <Clock className="h-5 w-5" />
                  </div>
                </div>
                <div className="mt-4">
                  <p className="text-3xl font-bold text-foreground" data-testid="dashboard-pending-quotes-count">
                    {pendingQuotes.length}
                  </p>
                  <p className="text-sm text-muted-foreground mt-1">Pending Quotes</p>
                  {pendingQuotes.length > 0 && (
                    <p className="text-xs text-muted-foreground mt-1">
                      {needsQuoteRows.length} need a quote · {awaitingCustomerQuotes.length} awaiting reply
                    </p>
                  )}
                </div>
              </Link>

              <div className="card-industrial p-5 animate-fade-in bg-gradient-to-br from-card via-card to-success/5 relative overflow-hidden" style={{ animationDelay: '50ms' }}>
                <div className="absolute -right-4 -top-4 w-24 h-24 bg-success/10 rounded-full blur-2xl pointer-events-none"></div>
                <div className="flex items-start justify-between">
                  <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-success/10 text-success">
                    <CheckCircle className="h-5 w-5" />
                  </div>
                </div>
                <div className="mt-4">
                  <p className="text-3xl font-bold text-foreground">{quotesThisWeek}</p>
                  <p className="text-sm text-muted-foreground mt-1">Quotes This Week</p>
                </div>
              </div>

              <div className="card-industrial p-5 animate-fade-in bg-gradient-to-br from-card via-card to-primary/5 relative overflow-hidden" style={{ animationDelay: '100ms' }}>
                <div className="absolute -right-4 -top-4 w-24 h-24 bg-primary/10 rounded-full blur-2xl pointer-events-none"></div>
                <div className="flex items-start justify-between">
                  <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-primary/10 text-primary">
                    <IndianRupee className="h-5 w-5" />
                  </div>
                </div>
                <div className="mt-4">
                  <p className="text-3xl font-bold text-foreground" data-testid="dashboard-pipeline-value">
                    {formatINR(pipelineValue, false)}
                  </p>
                  <p className="text-sm text-muted-foreground mt-1">Pipeline Value</p>
                </div>
              </div>

              <div className="card-industrial p-5 animate-fade-in bg-gradient-to-br from-card via-card to-blue-500/5 relative overflow-hidden" style={{ animationDelay: '150ms' }}>
                <div className="absolute -right-4 -top-4 w-24 h-24 bg-blue-500/10 rounded-full blur-2xl pointer-events-none"></div>
                <div className="flex items-start justify-between">
                  <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-blue-500/10 text-blue-500">
                    <Package className="h-5 w-5" />
                  </div>
                </div>
                <div className="mt-4">
                  <p className="text-3xl font-bold text-foreground">{activeOrders.length}</p>
                  <p className="text-sm text-muted-foreground mt-1">Active Orders</p>
                </div>
              </div>
            </div>

            {/* Whom to chase (#592): quotes and accepted orders waiting on the customer. */}
            <FollowUpsPanel />

            <div className="grid gap-6 lg:grid-cols-2">
              {/* Pending Quotes */}
              <div className="card-industrial overflow-hidden animate-fade-in" style={{ animationDelay: '200ms' }}>
                <div className="p-4 border-b border-border flex items-center justify-between">
                  <h2 className="font-semibold text-foreground">Pending Quotes</h2>
                  <Link to="/dashboard/quotes" className="text-sm text-primary hover:underline flex items-center gap-1">
                    View All
                    <ArrowRight className="h-3 w-3" />
                  </Link>
                </div>
                <div className="divide-y divide-border">
                  {pendingQuotes.slice(0, 5).map((request) => (
                    <Link
                      key={request.key}
                      to={request.href}
                      className="flex items-center gap-4 p-4 hover:bg-muted/30 transition-colors"
                    >
                      <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-muted shrink-0">
                        <FileText className="h-5 w-5 text-muted-foreground" />
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <p className="text-sm font-medium text-foreground truncate">{request.title}</p>
                          {REVIEW_STAGES.includes(request.status) && (
                            <ReviewStageBadge stage={request.status} className="px-2 py-0.5 text-[10px]" />
                          )}
                        </div>
                        <p className="text-xs text-muted-foreground mt-0.5">
                          {request.customer?.name || 'Unknown customer'}
                          {request.lines.length > 0
                            ? ` • ${request.lines.length} ${request.lines.length === 1 ? 'part' : 'parts'}`
                            : ''}
                          {request.orderNumber ? ` • ${request.orderNumber}` : ''}
                        </p>
                      </div>
                      {(request.status === 'needs_quote' || request.status === 'quote_rejected') && request.total === 0 ? (
                        <span className="text-xs font-medium text-amber-700 dark:text-amber-400 whitespace-nowrap">
                          Awaiting quote
                        </span>
                      ) : (
                        <p className="font-mono font-semibold text-foreground whitespace-nowrap">
                          {formatINR(request.total, false)}
                        </p>
                      )}
                    </Link>
                  ))}
                  {pendingQuotes.length === 0 && (
                    <div className="p-8 text-center">
                      <p className="text-sm text-muted-foreground">No pending quotes</p>
                    </div>
                  )}
                </div>
              </div>

              {/* Active Orders */}
              <div className="card-industrial overflow-hidden animate-fade-in" style={{ animationDelay: '250ms' }}>
                <div className="p-4 border-b border-border flex items-center justify-between">
                  <h2 className="font-semibold text-foreground">Active Orders</h2>
                  <Link to="/dashboard/orders" className="text-sm text-primary hover:underline flex items-center gap-1">
                    View All
                    <ArrowRight className="h-3 w-3" />
                  </Link>
                </div>
                <div className="divide-y divide-border">
                  {activeOrders.slice(0, 5).map((order) => (
                    <Link
                      key={order.id}
                      to={`/dashboard/orders/${order.id}`}
                      className="flex items-center gap-4 p-4 hover:bg-muted/30 transition-colors"
                    >
                      <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-muted">
                        <Package className="h-5 w-5 text-muted-foreground" />
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <p className="font-mono text-sm font-medium text-foreground">{order.orderNumber}</p>
                          <span className={cn(
                            "px-2 py-0.5 rounded-full text-[10px] font-medium capitalize",
                            orderStatusColors[order.status] || "bg-muted text-muted-foreground"
                          )}>
                            {order.status.replace("_", " ")}
                          </span>
                        </div>
                        <p className="text-xs text-muted-foreground mt-0.5">
                          {order.billingName || order.customer?.name || 'Unknown customer'} • {order.items?.length ?? 0} {(order.items?.length ?? 0) === 1 ? 'item' : 'items'}
                        </p>
                      </div>
                      <p className="font-mono font-semibold text-foreground">{formatINR(order.totalAmount, false)}</p>
                    </Link>
                  ))}

                  {activeOrders.length === 0 && (
                    <div className="p-8 text-center">
                      <p className="text-sm text-muted-foreground">No active orders</p>
                    </div>
                  )}
                </div>
              </div>
            </div>
          </>
        )}

        {/* Quick Actions */}
        <div className="grid gap-4 sm:grid-cols-3 animate-fade-in" style={{ animationDelay: '300ms' }}>
          <Link
            to="/dashboard/quote/new"
            className="card-industrial p-6 group hover:border-primary/50 hover:shadow-glow transition-all duration-300"
          >
            <div className="flex items-center gap-4">
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-primary/10 text-primary group-hover:bg-primary group-hover:text-primary-foreground transition-all duration-300">
                <Plus className="h-6 w-6" />
              </div>
              <div>
                <p className="font-semibold text-foreground">New Quote</p>
                <p className="text-xs text-muted-foreground">Start a new customer quote</p>
              </div>
            </div>
          </Link>

          <Link
            to="/dashboard/quotes"
            className="card-industrial p-6 group hover:border-primary/50 hover:shadow-glow transition-all duration-300"
          >
            <div className="flex items-center gap-4">
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-blue-500/10 text-blue-500 group-hover:bg-blue-500 group-hover:text-white transition-all duration-300">
                <FileText className="h-6 w-6" />
              </div>
              <div>
                <p className="font-semibold text-foreground">All Quotes</p>
                <p className="text-xs text-muted-foreground">Browse and manage quotes</p>
              </div>
            </div>
          </Link>

          <Link
            to="/dashboard/orders"
            className="card-industrial p-6 group hover:border-primary/50 hover:shadow-glow transition-all duration-300"
          >
            <div className="flex items-center gap-4">
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-success/10 text-success group-hover:bg-success group-hover:text-white transition-all duration-300">
                <Package className="h-6 w-6" />
              </div>
              <div>
                <p className="font-semibold text-foreground">Orders</p>
                <p className="text-xs text-muted-foreground">Track production orders</p>
              </div>
            </div>
          </Link>
        </div>
      </div>
    </>
  );
}
