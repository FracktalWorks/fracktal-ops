import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  FileText, Clock, CheckCircle, Send, Calendar,
  ArrowRight, Loader2, AlertCircle, Package, RefreshCw, Info, ChevronRight,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { getAuthHeaders } from '@/lib/api';
import { guestOrderIdsQueryParam } from '@/lib/guestOrders';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

interface OrderItem {
  id: string;
  fileName: string;
  quantity: number;
  unitPrice: number;
  totalPrice: number;
  materialName?: string;
  color?: string;
  processName?: string;
}

interface QuoteLineItem {
  id: string;
  status: 'draft' | 'sent' | 'accepted' | 'rejected';
  orderId?: string;
}

interface ConfirmedOrder {
  id: string;
  orderNumber: string;
  status: string;
  subtotal: number;
  taxAmount: number;
  totalAmount: number;
  placedAt: string;
  items: OrderItem[];
  quoteLineItems?: QuoteLineItem[];
}

export default function CustomerQuotesPage() {
  const [orders, setOrders]   = useState<ConfirmedOrder[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState<string | null>(null);
  const navigate = useNavigate();

  const fetchConfirmedOrders = async () => {
    try {
      setLoading(true);
      setError(null);
      const res = await fetch(
        `${BACKEND}/api/customers/orders/all?status_filter=confirmed&limit=200${guestOrderIdsQueryParam()}`,
        { headers: getAuthHeaders() },
      );
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setOrders(data.orders || []);
    } catch (err: any) {
      setError(err.message || 'Failed to load confirmed orders');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { fetchConfirmedOrders(); }, []);

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      {/* Header */}
      <div className="animate-fade-in">
        <div className="flex items-center justify-between mb-1">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <FileText className="h-5 w-5 text-primary" />
            </div>
            <h1 className="text-3xl font-bold text-foreground">My Quotes</h1>
          </div>
          <button
            onClick={fetchConfirmedOrders}
            disabled={loading}
            className="btn-secondary text-sm"
          >
            <RefreshCw className={cn('h-4 w-4', loading && 'animate-spin')} />
            Refresh
          </button>
        </div>
        <p className="text-muted-foreground ml-[52px]">
          Your confirmed orders with approximate pricing
        </p>
      </div>

      {/* Disclaimer Banner */}
      <div className="flex items-start gap-3 rounded-xl border border-amber-500/30 bg-amber-500/5 p-4">
        <Info className="h-5 w-5 text-amber-500 shrink-0 mt-0.5" />
        <div>
          <p className="text-sm font-medium text-amber-500">Approximate Pricing</p>
          <p className="text-xs text-amber-500/80 mt-0.5">
            This is an approximate value and the final quotation may vary. Our team will review and provide a final quote.
          </p>
        </div>
      </div>

      {/* Stats */}
      {/* Stats */}
      <div className="grid gap-4 sm:grid-cols-3">
        {/* Confirmed Orders Card (Clickable) */}
        <div 
          onClick={() => navigate('/orders')}
          className="rounded-2xl bg-card border border-border p-5 shadow-sm cursor-pointer hover:border-primary/60 transition-colors duration-300"
        >
          <div className="flex items-center gap-4">
            <div className="h-12 w-12 rounded-xl bg-primary/15 flex items-center justify-center shrink-0 border border-primary/20">
              <Package className="h-6 w-6 text-primary" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground tracking-tight">{orders.length}</p>
              <p className="text-sm font-medium text-muted-foreground">Confirmed Orders</p>
            </div>
          </div>
        </div>

        {/* Total Parts Card */}
        <div className="rounded-2xl bg-card border border-border p-5 shadow-sm hover:border-primary/60 transition-colors duration-300">
          <div className="flex items-center gap-4">
            <div className="h-12 w-12 rounded-xl bg-blue-500/15 flex items-center justify-center shrink-0 border border-blue-500/20">
              <FileText className="h-6 w-6 text-blue-500" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground tracking-tight">
                {orders.reduce((sum, o) => sum + (o.items?.length || 0), 0)}
              </p>
              <p className="text-sm font-medium text-muted-foreground">Total Parts</p>
            </div>
          </div>
        </div>

        {/* Total Value Card */}
        <div className="rounded-2xl bg-card border border-border p-5 shadow-sm hover:border-primary/60 transition-colors duration-300">
          <div className="flex items-center gap-4">
            <div className="h-12 w-12 rounded-xl bg-success/15 flex items-center justify-center shrink-0 border border-success/20">
              <CheckCircle className="h-6 w-6 text-success" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground tracking-tight">
                ₹{orders.reduce((sum, o) => sum + (o.totalAmount || 0), 0).toLocaleString()}
              </p>
              <p className="text-sm font-medium text-muted-foreground">Total Value (approx)</p>
            </div>
          </div>
        </div>
      </div>

      {/* Loading */}
      {loading && (
        <div className="rounded-2xl bg-gradient-to-b from-card/95 via-card/80 to-card/95 backdrop-blur-xl border border-slate-300 dark:border-border/80 p-12 flex items-center justify-center gap-3 text-muted-foreground shadow-[0_10px_35px_rgba(15,23,42,0.10)] dark:shadow-[0_20px_60px_rgba(0,0,0,0.35)]">
          <Loader2 className="h-5 w-5 animate-spin text-primary" />
          Loading your confirmed orders…
        </div>
      )}

      {/* Error */}
      {!loading && error && (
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
              onClick={fetchConfirmedOrders}
              className="mt-2 inline-flex items-center gap-2 px-5 py-2.5 rounded-xl font-semibold text-sm gradient-primary text-primary-foreground shadow-glow hover:shadow-[0_0_25px_hsl(var(--primary)/0.5)] hover:scale-[1.03] active:scale-[0.97] transition-all duration-300"
            >
              <RefreshCw className="h-4 w-4" />
              Try Again
            </button>
          </div>
        </div>
      )}

      {/* Orders List */}
      {!loading && !error && (
        <>
          {orders.length === 0 ? (
            <div className="py-6 w-full">
              <div className="group relative w-full rounded-3xl bg-gradient-to-b from-card/95 via-card/80 to-card/95 backdrop-blur-2xl border border-slate-300 dark:border-border/80 p-10 sm:p-16 text-center shadow-[0_10px_35px_rgba(15,23,42,0.10)] dark:shadow-[0_20px_60px_rgba(0,0,0,0.35)] transition-all duration-500 hover:border-primary/50 hover:shadow-[0_0_45px_hsl(var(--primary)/0.2)] overflow-hidden">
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
                      <FileText className="h-9 w-9 text-primary drop-shadow-[0_0_10px_hsl(var(--primary)/0.5)] transition-transform duration-300" />
                    </div>
                  </div>

                  {/* Typography */}
                  <h3 className="text-2xl font-extrabold text-foreground tracking-tight mb-2 bg-gradient-to-r from-foreground via-foreground to-primary/80 bg-clip-text">
                    No Confirmed Orders Yet
                  </h3>
                  <p className="text-sm text-muted-foreground mb-8 max-w-2xl leading-relaxed font-sans">
                    Configure your manufacturing specifications and click "Confirm Order" to save and track your quotes here.
                  </p>

                  {/* Interactive Action Button */}
                  <Link
                    to="/"
                    className="btn-3d group/btn relative inline-flex items-center gap-3 px-8 py-3.5 rounded-2xl font-semibold text-sm transition-all duration-300 shadow-[0_0_25px_hsl(var(--primary)/0.3)] hover:shadow-[0_0_35px_hsl(var(--primary)/0.5)] hover:scale-105 active:scale-95 overflow-hidden border border-primary/40 bg-gradient-to-r from-primary via-primary to-primary/90 text-primary-foreground"
                  >
                    <Package className="h-4 w-4 transition-transform duration-300 group-hover/btn:-translate-y-0.5" />
                    <span>Upload & Quote Parts</span>
                    <ChevronRight className="h-4 w-4 transition-transform duration-300 group-hover/btn:translate-x-1" />
                  </Link>
                </div>
              </div>
            </div>
          ) : (
            <div className="space-y-3">
              {orders.map((order, index) => {
                const itemCount = order.items?.length || 0;

                return (
                  <div
                    key={order.id}
                    className="card-industrial overflow-hidden animate-fade-in group hover:border-primary/50 hover:shadow-elevated hover:-translate-y-1 hover:scale-[1.002] transition-all duration-500 dark:hover:shadow-[0_0_30px_hsl(var(--primary)/0.1)]"
                    style={{ animationDelay: `${index * 50}ms` }}
                  >
                    <div className="p-5">
                      <div className="flex items-start gap-4">
                        {/* Icon */}
                        <div className="h-12 w-12 rounded-xl bg-primary/10 flex items-center justify-center shrink-0">
                          <Package className="h-5 w-5 text-primary" />
                        </div>

                        {/* Main info */}
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-3 flex-wrap">
                            <p className="font-mono text-base font-semibold text-foreground">
                              {order.orderNumber}
                            </p>
                            {(() => {
                              const quotes = order.quoteLineItems || [];
                              if (quotes.some((q) => q.status === 'accepted')) {
                                return (
                                  <span className="px-2.5 py-0.5 rounded-full text-xs font-medium flex items-center gap-1 bg-green-500/10 text-green-500">
                                    <CheckCircle className="h-3 w-3" />
                                    Approved
                                  </span>
                                );
                              }
                              if (quotes.some((q) => q.status === 'sent')) {
                                return (
                                  <span className="px-2.5 py-0.5 rounded-full text-xs font-medium flex items-center gap-1 bg-blue-500/10 text-blue-500">
                                    <FileText className="h-3 w-3" />
                                    Quote Ready
                                  </span>
                                );
                              }
                              return (
                                <span className="px-2.5 py-0.5 rounded-full text-xs font-medium flex items-center gap-1 bg-amber-500/10 text-amber-500">
                                  <Clock className="h-3 w-3" />
                                  Pending Review
                                </span>
                              );
                            })()}
                          </div>

                          <div className="mt-1 flex items-center gap-4 text-xs text-muted-foreground flex-wrap">
                            <span>{itemCount} part{itemCount !== 1 ? 's' : ''}</span>
                            <span>Confirmed {new Date(order.placedAt).toLocaleDateString()}</span>
                          </div>

                          {/* Items preview */}
                          {itemCount > 0 && (
                            <div className="mt-3 flex flex-wrap gap-2">
                              {order.items.slice(0, 3).map((item) => (
                                <span
                                  key={item.id}
                                  className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-muted text-xs text-muted-foreground"
                                >
                                  <Package className="h-3 w-3" />
                                  {item.fileName || 'Part'} × {item.quantity}
                                  {item.materialName && ` · ${item.materialName}`}
                                </span>
                              ))}
                              {itemCount > 3 && (
                                <span className="inline-flex items-center px-2 py-1 rounded-md bg-muted text-xs text-muted-foreground">
                                  +{itemCount - 3} more
                                </span>
                              )}
                            </div>
                          )}
                        </div>

                        {/* Price + CTA */}
                        <div className="text-right shrink-0">
                          <p className="font-mono text-xl font-bold text-foreground">
                            ₹{(order.totalAmount || 0).toLocaleString()}
                          </p>
                          <p className="text-xs text-muted-foreground">incl. GST (approx)</p>

                          {(() => {
                            const quotes = order.quoteLineItems || [];
                            const acceptedQuote = quotes.find((q) => q.status === 'accepted');
                            const sentQuote = quotes.find((q) => q.status === 'sent');

                            if (acceptedQuote && acceptedQuote.orderId) {
                              return (
                                <button
                                  onClick={() => navigate(`/checkout?orderId=${acceptedQuote.orderId}`)}
                                  className="btn-primary mt-3 text-sm inline-flex bg-green-600 hover:bg-green-700 text-white"
                                >
                                  Complete Payment
                                  <ArrowRight className="h-3.5 w-3.5" />
                                </button>
                              );
                            }

                            if (sentQuote) {
                              return (
                                <button
                                  onClick={() => navigate(`/quote/${sentQuote.id}`)}
                                  className="btn-primary mt-3 text-sm inline-flex bg-blue-600 hover:bg-blue-700 text-white"
                                >
                                  Review Quote
                                  <ArrowRight className="h-3.5 w-3.5" />
                                </button>
                              );
                            }

                            return (
                              <button
                                onClick={() => navigate(`/checkout?orderId=${order.id}`)}
                                className="btn-primary mt-3 text-sm inline-flex"
                              >
                                Proceed to Checkout
                                <ArrowRight className="h-3.5 w-3.5" />
                              </button>
                            );
                          })()}
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
}
