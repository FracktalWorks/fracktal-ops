import { useEffect, useState } from 'react';
import { formatINR } from '@/lib/money';
import { useNavigate } from 'react-router-dom';
import { Package, Clock, CheckCircle, Truck, XCircle, RefreshCw, AlertCircle, Loader2, ChevronRight, FileText, ShoppingCart } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useCustomerAuthStore } from '@/store/authStore';
import { getAuthHeaders, extractErrorMessage } from '@/lib/api';
import { guestOrderIdsQueryParam } from '@/lib/guestOrders';
import { openRazorpayCheckout, pollForOrderPaid, processPaymentRetry } from '@/lib/razorpay';
import { toast } from '@/hooks/use-toast';
import axios from 'axios';
import { DiscardDraftButton } from '@/components/customer/DiscardDraftButton';
import { useOnlinePayments } from '@/lib/checkoutMode';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

const statusConfig: Record<string, { label: string; icon: any; color: string }> = {
  pending_payment: {
    label: 'Awaiting payment',
    icon: AlertCircle,
    color: 'bg-warning/20 text-warning-foreground border-warning/50',
  },
  model_confirmed: {
    label: 'Parts confirmed',
    icon: FileText,
    color: 'bg-muted text-muted-foreground',
  },
  quote_approved: {
    label: 'Quote accepted',
    icon: CheckCircle,
    color: 'bg-teal-100 text-teal-800',
  },
  placed: {
    label: 'Placed',
    icon: CheckCircle,
    color: 'bg-green-100 text-green-800',
  },
  confirmed: {
    label: 'Confirmed',
    icon: FileText,
    color: 'bg-blue-100 text-blue-800',
  },
  in_production: {
    label: 'In production',
    icon: Package,
    color: 'bg-purple-100 text-purple-800',
  },
  quality_check: {
    label: 'Quality check',
    icon: CheckCircle,
    color: 'bg-yellow-100 text-yellow-800',
  },
  ready: {
    label: 'Ready',
    icon: Package,
    color: 'bg-blue-100 text-blue-800',
  },
  shipped: {
    label: 'Shipped',
    icon: Truck,
    color: 'bg-indigo-100 text-indigo-800',
  },
  delivered: {
    label: 'Delivered',
    icon: CheckCircle,
    color: 'bg-green-100 text-green-800',
  },
};

interface OrderItem {
  id: string;
  fileName: string;
  quantity: number;
}

interface Order {
  id: string;
  orderNumber: string;
  status: string;
  totalAmount: number;
  placedAt: string;
  items: OrderItem[];
  projectName?: string;
  reviewBeforePayment?: boolean;
  /** needs_quote / quote_sent / quote_rejected while a submitted order awaits its quote. */
  reviewStage?: string | null;
  /** Drafts only: when its quoted prices expired, if they have (#397). */
  pricesExpiredAt?: string | null;
}

export default function OrdersListPage() {
  const onlinePayments = useOnlinePayments();
  const navigate = useNavigate();
  const { user } = useCustomerAuthStore();
  const [orders, setOrders] = useState<Order[]>([]);
  // 'model_confirmed' orders: the customer pressed Continue but never
  // finished checkout. Not placed orders, so kept apart from `orders`.
  const [awaitingOrders, setAwaitingOrders] = useState<Order[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [retryingOrderId, setRetryingOrderId] = useState<string | null>(null);

  const handleRetryPayment = async (orderId: string) => {
    try {
      setRetryingOrderId(orderId);

      const success = await processPaymentRetry(
        orderId,
        `${BACKEND}/api`,
        {},
        toast
      );

      if (success || !success) {
        // Refresh the list regardless of success or failure/cancellation, 
        // as the order might have become paid in the background.
        fetchOrders();
      }
    } finally {
      setRetryingOrderId(null);
    }
  };

  const fetchOrderList = async (statusQuery: string): Promise<Order[]> => {
    const res = await fetch(
      `${BACKEND}/api/customers/orders/all?limit=200${statusQuery}${guestOrderIdsQueryParam()}`,
      { headers: getAuthHeaders() },
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    return data.orders || [];
  };

  const fetchOrders = async () => {
    try {
      setLoading(true);
      setError(null);
      // Scoping: the backend itself now scopes this — a logged-in user's JWT
      // (sent via getAuthHeaders) gets only their own orders server-side;
      // without one, only orders whose id this browser already knows about
      // (guestOrderIdsQueryParam, recorded at checkout) are returned. No more
      // "show everyone's orders" fallback.
      //
      // The default list excludes 'model_confirmed' (pre-checkout) server-side;
      // those are fetched separately for the "Awaiting checkout" section.
      const [placed, awaiting] = await Promise.all([
        fetchOrderList(''),
        fetchOrderList('&status_filter=model_confirmed'),
      ]);

      // Filter out draft / unplaced cart orders
      setOrders(placed.filter((o) => o.status !== 'draft'));
      setAwaitingOrders(awaiting);
    } catch (err: any) {
      setError(extractErrorMessage(err, "We couldn't load your orders. Refresh the page to try again."));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchOrders();
  }, [user]);

  if (loading) {
    return (
      <div className="max-w-4xl mx-auto flex flex-col items-center justify-center py-24 text-muted-foreground">
        <Loader2 className="h-8 w-8 animate-spin mb-4" />
        <p>Loading your orders...</p>
      </div>
    );
  }

  if (error) {
    return (
      <div className="max-w-4xl mx-auto">
        <div className="group relative rounded-2xl bg-gradient-to-b from-card/95 via-card/80 to-card/95 backdrop-blur-xl border border-destructive/30 p-8 text-center shadow-[0_10px_35px_rgba(15,23,42,0.10)] dark:shadow-[0_20px_60px_rgba(0,0,0,0.35)] overflow-hidden animate-fade-in">
          {/* Background glow */}
          <div className="pointer-events-none absolute -top-16 left-1/2 -translate-x-1/2 h-32 w-32 rounded-full bg-destructive/15 blur-[60px]" />

          <div className="relative z-10 flex flex-col items-center gap-3">
            <div className="relative mb-1">
              <div className="absolute inset-0 rounded-xl bg-destructive/20 blur-lg animate-pulse" />
              <div className="relative flex h-14 w-14 items-center justify-center rounded-xl bg-destructive/10 border border-destructive/30">
                <AlertCircle className="h-7 w-7 text-destructive" />
              </div>
            </div>

            <h3 className="text-lg font-bold text-foreground">Failed to Load Orders</h3>
            <p className="text-sm text-muted-foreground max-w-sm">{error}</p>

            <button
              onClick={fetchOrders}
              className="mt-2 inline-flex items-center gap-2 px-5 py-2.5 rounded-xl font-semibold text-sm gradient-primary text-primary-foreground shadow-glow hover:shadow-[0_0_25px_hsl(var(--primary)/0.5)] hover:scale-[1.03] active:scale-[0.97] transition-all duration-300"
            >
              <RefreshCw className="h-4 w-4" />
              Try Again
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (orders.length === 0 && awaitingOrders.length === 0) {
    return (
      <div className="py-6 w-full">
        <div className="group relative w-full rounded-3xl bg-gradient-to-b from-card/95 via-card/80 to-card/95 backdrop-blur-2xl border border-border/80 p-10 sm:p-16 text-center shadow-[0_20px_60px_rgba(0,0,0,0.35)] transition-all duration-500 hover:border-primary/50 hover:shadow-[0_0_45px_hsl(var(--primary)/0.2)] overflow-hidden">
          {/* Background ambient neon orbs */}
          <div className="pointer-events-none absolute -top-24 -left-24 h-64 w-64 rounded-full bg-primary/20 blur-[80px] transition-all duration-700 group-hover:bg-primary/30 group-hover:scale-125 opacity-60" />
          <div className="pointer-events-none absolute -bottom-24 -right-24 h-64 w-64 rounded-full bg-accent/20 blur-[80px] transition-all duration-700 group-hover:bg-accent/30 group-hover:scale-125 opacity-40" />

          {/* Glowing decorative grid pattern */}
          <div className="absolute inset-0 bg-[linear-gradient(to_right,#8080800a_1px,transparent_1px),linear-gradient(to_bottom,#8080800a_1px,transparent_1px)] bg-[size:24px_24px] pointer-events-none opacity-50" />

          <div className="relative z-10 flex flex-col items-center">
            {/* Multi-layered neon pulsing icon container */}
            <div className="relative mb-6">
              <div className="absolute inset-0 rounded-2xl bg-primary/20 blur-xl transition-all duration-500 group-hover:bg-primary/40" />
              <div className="relative flex h-20 w-20 items-center justify-center rounded-2xl bg-gradient-to-br from-card via-card/90 to-secondary border border-primary/30 shadow-[0_0_25px_hsl(var(--primary)/0.15)] transition-transform duration-500">
                <Package className="h-9 w-9 text-primary drop-shadow-[0_0_10px_hsl(var(--primary)/0.5)] transition-transform duration-300" />
              </div>
            </div>

            {/* Typography */}
            <h2 className="text-2xl font-extrabold text-foreground tracking-tight mb-2 bg-gradient-to-r from-foreground via-foreground to-primary/80 bg-clip-text">
              No Orders Placed Yet
            </h2>
            <p className="text-sm text-muted-foreground mb-8 max-w-2xl leading-relaxed font-sans">
              You haven't submitted any manufacturing orders yet. Upload your parts to get a quote.
            </p>

            {/* Interactive Action Button */}
            <button
              onClick={() => navigate('/')}
              className="btn-3d group/btn relative inline-flex items-center gap-3 px-8 py-3.5 rounded-2xl font-semibold text-sm transition-all duration-300 shadow-[0_0_25px_hsl(var(--primary)/0.3)] hover:shadow-[0_0_35px_hsl(var(--primary)/0.5)] hover:scale-105 active:scale-95 overflow-hidden border border-primary/40 bg-gradient-to-r from-primary via-primary to-primary/90 text-primary-foreground"
            >
              <span>Get an Instant Quote</span>
              <ChevronRight className="h-4 w-4 transition-transform duration-300 group-hover/btn:translate-x-1" />
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto">
      {/* Simple Header Card */}
      <div className="sticky top-4 z-30 mb-6 transition-all duration-300">
        <div className="rounded-2xl bg-card border border-border p-6 shadow-sm hover:border-primary/60 transition-colors duration-300">
          <div className="flex items-center justify-between">
            <div>
              <h1 className="text-2xl sm:text-3xl font-extrabold text-foreground tracking-tight">My orders</h1>
              <p className="text-sm text-muted-foreground mt-1">
                Track your orders and view details
              </p>
            </div>
            <button
              onClick={fetchOrders}
              disabled={loading}
              className="px-4 py-2 text-sm rounded-xl transition-all shadow-sm flex items-center gap-2 bg-primary text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
            >
              <RefreshCw className={cn('h-4 w-4', loading && 'animate-spin')} />
              Refresh
            </button>
          </div>
        </div>
      </div>

      {awaitingOrders.length > 0 && (
        <section aria-labelledby="awaiting-checkout-heading" className="mb-8">
          <div className="mb-3">
            <h2 id="awaiting-checkout-heading" className="text-base font-bold text-foreground">
              Awaiting checkout
            </h2>
            <p className="text-xs text-muted-foreground mt-0.5">
              Models you confirmed but haven't checked out. These are not orders yet.
            </p>
          </div>
          <div className="space-y-3">
            {awaitingOrders.map((order) => {
              const itemCount = order.items?.length || 0;
              // Quoted prices are valid 30 days (#397): an expired draft is
              // re-priced from the project, not checked out at a stale total.
              const expiredOn = order.pricesExpiredAt ? new Date(order.pricesExpiredAt) : null;
              const goToCheckout = () => { if (!expiredOn) navigate(`/checkout?orderId=${order.id}`); };
              return (
                <div
                  key={order.id}
                  id={`awaiting-checkout-${order.id}`}
                  onClick={goToCheckout}
                  className={cn(
                    'bg-card rounded-md border border-dashed border-border p-4 transition-colors',
                    expiredOn ? 'opacity-80' : 'hover:border-primary/60 cursor-pointer',
                  )}
                >
                  <div className="flex items-start justify-between gap-4">
                    <div className="min-w-0">
                      <p className="font-mono text-sm font-semibold text-foreground">{order.orderNumber}</p>
                      {order.projectName && (
                        <p className="text-xs font-semibold text-primary mt-1">{order.projectName}</p>
                      )}
                      <p className="text-xs text-muted-foreground mt-1">
                        {itemCount} {itemCount === 1 ? 'item' : 'items'} · Confirmed on{' '}
                        {new Date(order.placedAt).toLocaleDateString('en-IN', {
                          day: 'numeric',
                          month: 'short',
                          year: 'numeric',
                        })}
                      </p>
                    </div>
                    <span className="px-2.5 py-1 rounded-md text-xs font-medium flex items-center gap-1.5 border border-border bg-muted text-muted-foreground shrink-0">
                      <ShoppingCart className="h-3.5 w-3.5" />
                      Awaiting checkout
                    </span>
                  </div>
                  <div className="flex items-center justify-between pt-3 mt-3 border-t border-border">
                    <div className="text-base font-bold text-foreground font-mono">
                      {formatINR((order.totalAmount || 0), false)}
                    </div>
                    <div className="flex items-center gap-2">
                    {/* Drop a draft they won't check out (#574). */}
                    <DiscardDraftButton
                      orderId={order.id}
                      orderNumber={order.orderNumber}
                      onDiscarded={() => setAwaitingOrders((list) => list.filter((o) => o.id !== order.id))}
                    />
                    {expiredOn ? (
                      <p className="text-xs text-amber-700 dark:text-amber-400 text-right" data-testid={`prices-expired-${order.id}`}>
                        Prices expired on {expiredOn.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })}.
                        <br />Open the project and press Calculate to re-price.
                      </p>
                    ) : (
                    <button
                      id={`continue-to-checkout-${order.id}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        goToCheckout();
                      }}
                      className="px-3 py-1.5 rounded-md bg-primary text-primary-foreground text-xs font-semibold hover:bg-primary/90 transition-colors flex items-center gap-1.5"
                    >
                      Continue to checkout
                      <ChevronRight className="h-3.5 w-3.5" />
                    </button>
                    )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {orders.length === 0 && (
        <p className="text-sm text-muted-foreground text-center py-6">No orders placed yet.</p>
      )}

      <div className="space-y-4">
        {orders.map((order) => {
          // Submitted for review: being reviewed, then "Quote ready" once staff
          // send it (no email yet, #395: this is how the customer finds out).
          const underReview = order.status === 'placed' && order.reviewBeforePayment;
          const quoteReady = underReview && order.reviewStage === 'quote_sent';
          const status = quoteReady
            ? { label: 'Quote ready', icon: CheckCircle, color: 'bg-sky-100 text-sky-800' }
            : underReview
            ? { label: 'Under review', icon: FileText, color: 'bg-amber-100 text-amber-800' }
            : statusConfig[order.status] ?? {
            label: order.status.replace('_', ' ').replace(/\b\w/g, l => l.toUpperCase()),
            icon: Clock,
            color: 'bg-secondary text-foreground',
          };
          const StatusIcon = status.icon;
          const itemCount = order.items?.length || 0;

          return (
            <div
              key={order.id}
              onClick={() => navigate(`/order/${order.id}`)}
              className="bg-card rounded-xl border border-border p-5 hover:shadow-elevated hover:border-primary/50 transition-all cursor-pointer shadow-card"
            >
              <div className="flex items-start justify-between mb-3">
                <div>
                  <p className="font-mono text-sm font-semibold text-foreground">
                    {order.orderNumber}
                  </p>
                  {order.projectName && (
                    <p className="text-xs font-semibold text-primary mt-1">
                      {order.projectName}
                    </p>
                  )}
                  <p className="text-xs text-muted-foreground mt-1">
                    Placed on {new Date(order.placedAt).toLocaleDateString('en-IN', {
                      day: 'numeric',
                      month: 'short',
                      year: 'numeric',
                    })}
                  </p>
                </div>
                <span
                  className={cn(
                    'px-3 py-1 rounded-full text-xs font-medium flex items-center gap-1.5 shadow-sm border border-border/40',
                    status.color
                  )}
                >
                  <StatusIcon className="h-3.5 w-3.5" />
                  {status.label}
                </span>
              </div>

              <div className="flex items-center justify-between pt-3 border-t border-border">
                <div className="text-sm text-muted-foreground font-medium">
                  {itemCount} {itemCount === 1 ? 'item' : 'items'}
                </div>
                <div className="flex items-center gap-4">
                  {onlinePayments && (order.status === 'pending_payment' || order.status === 'quote_approved') && (
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        handleRetryPayment(order.id);
                      }}
                      disabled={retryingOrderId === order.id}
                      className="px-3 py-1.5 rounded-lg bg-warning hover:bg-warning/90 text-warning-foreground text-xs font-semibold transition-colors flex items-center gap-2"
                    >
                      {retryingOrderId === order.id
                        ? <Loader2 className="h-3 w-3 animate-spin" />
                        : order.status === 'quote_approved' ? 'Pay now' : 'Retry payment'}
                    </button>
                  )}
                  {quoteReady && (
                    <button
                      onClick={(e) => { e.stopPropagation(); navigate(`/order/${order.id}`); }}
                      className="px-3 py-1.5 rounded-lg bg-primary text-primary-foreground text-xs font-semibold hover:bg-primary/90 transition-colors"
                      data-testid={`view-quote-${order.id}`}
                    >
                      View quote
                    </button>
                  )}
                  {underReview ? (
                    // The stored total includes estimates for parts still in
                    // manual review: not a price the customer pays.
                    <div className="text-sm text-muted-foreground">Priced in your quote</div>
                  ) : (
                  <div className="text-lg font-bold text-foreground font-mono">
                    {formatINR((order.totalAmount || 0), false)}
                  </div>
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
