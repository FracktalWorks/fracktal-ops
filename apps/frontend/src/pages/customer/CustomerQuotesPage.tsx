import { useEffect, useState } from 'react';
import { formatINR } from '@/lib/money';
import { Link, useNavigate } from 'react-router-dom';
import {
  FileText, Clock, CheckCircle, XCircle, Calendar,
  ArrowRight, Loader2, AlertCircle, Package, RefreshCw, Info, ChevronRight,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { getAuthHeaders, extractErrorMessage } from '@/lib/api';
import { formatDate } from '@/lib/formatDate';
import { useOnlinePayments } from '@/lib/checkoutMode';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

// Mirrors quotes.py's _serialize_line_item(for_customer=True) shape --
// see GET /api/customers/quotes.
interface QuoteLineItem {
  id: string;
  status: 'sent' | 'accepted' | 'rejected';
  quantity: number;
  color?: string;
  calculatedPrice: number;
  taxAmount: number;
  shippingPrice: number;
  folderPath?: string;
  fileName?: string;
  createdAt: string;
  expiresAt?: string;
  material?: { id: string; name: string };
  process?: { id: string; name: string };
  order?: { id: string; orderNumber: string; status: string };
}

const STATUS_CONFIG: Record<string, { label: string; color: string; icon: typeof Clock }> = {
  sent: { label: 'Awaiting your reply', color: 'bg-amber-500/10 text-amber-700 dark:text-amber-500', icon: Clock },
  quoted: { label: 'Awaiting your reply', color: 'bg-amber-500/10 text-amber-700 dark:text-amber-500', icon: Clock },
  accepted: { label: 'Accepted', color: 'bg-success/10 text-success', icon: CheckCircle },
  rejected: { label: 'Declined', color: 'bg-destructive/10 text-destructive', icon: XCircle },
  superseded: { label: 'Superseded', color: 'bg-muted text-muted-foreground', icon: RefreshCw },
  cancelled: { label: 'Cancelled', color: 'bg-muted text-muted-foreground', icon: XCircle },
  expired: { label: 'Expired', color: 'bg-muted text-muted-foreground', icon: Clock },
};

export default function CustomerQuotesPage() {
  const onlinePayments = useOnlinePayments();
  const [quotes, setQuotes]   = useState<QuoteLineItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState<string | null>(null);
  const [needsAuth, setNeedsAuth] = useState(false);
  const navigate = useNavigate();

  const fetchQuotes = async () => {
    const headers = getAuthHeaders();
    if (!headers.Authorization) {
      setQuotes([]);
      setError(null);
      setNeedsAuth(true);
      setLoading(false);
      return;
    }
    try {
      setLoading(true);
      setError(null);
      setNeedsAuth(false);
      const res = await fetch(`${BACKEND}/api/customers/quotes`, { headers });
      if (res.status === 401) {
        setQuotes([]);
        setNeedsAuth(true);
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setQuotes(data.quotes || []);
    } catch (err: any) {
      setError(extractErrorMessage(err, "We couldn't load your quotes. Refresh the page to try again."));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { fetchQuotes(); }, []);

  const pendingCount = quotes.filter((q) => q.status === 'sent').length;
  const totalValue = quotes.reduce((sum, q) => {
    const isExpired = q.expiresAt ? new Date(q.expiresAt) < new Date() : false;
    if (q.status === 'rejected' || (q.status === 'sent' && isExpired)) return sum;
    return sum + q.calculatedPrice * q.quantity + q.taxAmount + q.shippingPrice;
  }, 0);

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      {/* Header */}
      <div className="animate-fade-in">
        <div className="flex items-center justify-between mb-1">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <FileText className="h-5 w-5 text-primary" />
            </div>
            <h1 className="text-3xl font-bold text-foreground">My quotes</h1>
          </div>
          <button
            onClick={fetchQuotes}
            disabled={loading}
            className="btn-secondary text-sm"
          >
            <RefreshCw className={cn('h-4 w-4', loading && 'animate-spin')} />
            Refresh
          </button>
        </div>
        <p className="text-muted-foreground ml-[52px]">
          Quotes our team has priced and sent you for review — different from{' '}
          <Link to="/orders" className="text-primary hover:underline">My orders</Link>,
          which are orders you've already placed.
        </p>
      </div>

      {/* Only when a quote actually waits on the customer (it showed over "0 awaiting"). */}
      {pendingCount > 0 && (
        <div className="flex items-start gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 p-4">
          <Info className="h-5 w-5 text-amber-700 dark:text-amber-500 shrink-0 mt-0.5" />
          <div>
            <p className="text-sm font-semibold text-amber-800 dark:text-amber-500">Review required</p>
            <p className="text-xs text-amber-900 dark:text-amber-500/80 mt-0.5">
              A quote below needs your answer before it becomes an order. Accepting one creates
              an order and {onlinePayments ? 'takes you to payment' : 'our team then sends you payment details'};
              declining one closes it.
            </p>
          </div>
        </div>
      )}

      {/* Stats */}
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="rounded-2xl bg-card border border-border p-5 shadow-sm hover:border-primary/60 transition-colors duration-300">
          <div className="flex items-center gap-4">
            <div className="h-12 w-12 rounded-xl bg-amber-500/15 flex items-center justify-center shrink-0 border border-amber-500/20">
              <Clock className="h-6 w-6 text-amber-700 dark:text-amber-500" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground tracking-tight">{pendingCount}</p>
              <p className="text-sm font-medium text-muted-foreground">Awaiting Your Review</p>
            </div>
          </div>
        </div>

        <div className="rounded-2xl bg-card border border-border p-5 shadow-sm hover:border-primary/60 transition-colors duration-300">
          <div className="flex items-center gap-4">
            <div className="h-12 w-12 rounded-xl bg-blue-500/15 flex items-center justify-center shrink-0 border border-blue-500/20">
              <FileText className="h-6 w-6 text-blue-500" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground tracking-tight">{quotes.length}</p>
              <p className="text-sm font-medium text-muted-foreground">Total Quotes</p>
            </div>
          </div>
        </div>

        <div className="rounded-2xl bg-card border border-border p-5 shadow-sm hover:border-primary/60 transition-colors duration-300">
          <div className="flex items-center gap-4">
            <div className="h-12 w-12 rounded-xl bg-success/15 flex items-center justify-center shrink-0 border border-success/20">
              <CheckCircle className="h-6 w-6 text-success" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground tracking-tight">
                ₹{totalValue.toLocaleString('en-IN', { maximumFractionDigits: 0 })}
              </p>
              <p className="text-sm font-medium text-muted-foreground">Active Quote Value</p>
            </div>
          </div>
        </div>
      </div>

      {/* Loading */}
      {loading && (
        <div className="rounded-2xl bg-gradient-to-b from-card/95 via-card/80 to-card/95 backdrop-blur-xl border border-slate-300 dark:border-border/80 p-12 flex items-center justify-center gap-3 text-muted-foreground shadow-[0_10px_35px_rgba(15,23,42,0.10)] dark:shadow-[0_20px_60px_rgba(0,0,0,0.35)]">
          <Loader2 className="h-5 w-5 animate-spin text-primary" />
          Loading your quotes…
        </div>
      )}

      {/* Signed out / session expired */}
      {!loading && needsAuth && (
        <div
          data-testid="quotes-sign-in-prompt"
          className="rounded-2xl bg-gradient-to-b from-card/95 via-card/80 to-card/95 backdrop-blur-xl border border-slate-300 dark:border-border/80 p-10 text-center shadow-[0_10px_35px_rgba(15,23,42,0.10)] dark:shadow-[0_20px_60px_rgba(0,0,0,0.35)] animate-fade-in"
        >
          <div className="flex flex-col items-center gap-3">
            <div className="flex h-14 w-14 items-center justify-center rounded-xl bg-primary/10 border border-primary/20">
              <FileText className="h-7 w-7 text-primary" />
            </div>
            <h3 className="text-lg font-bold text-foreground">Log in to view your quotes</h3>
            <p className="text-sm text-muted-foreground max-w-sm">
              Sign in to review quotes our team has priced and sent you.
            </p>
            <div className="mt-2 flex flex-wrap items-center justify-center gap-3">
              <Link
                to="/login"
                className="btn-primary inline-flex items-center gap-2 px-5 py-2.5 text-sm"
              >
                Sign in
                <ArrowRight className="h-4 w-4" />
              </Link>
              <Link to="/" className="btn-secondary inline-flex items-center gap-2 px-5 py-2.5 text-sm">
                Upload &amp; Quote Parts
              </Link>
            </div>
          </div>
        </div>
      )}

      {/* Error */}
      {!loading && !needsAuth && error && (
        <div className="group relative rounded-2xl bg-gradient-to-b from-card/95 via-card/80 to-card/95 backdrop-blur-xl border border-destructive/30 p-8 text-center shadow-[0_10px_35px_rgba(15,23,42,0.10)] dark:shadow-[0_20px_60px_rgba(0,0,0,0.35)] overflow-hidden animate-fade-in">
          <div className="pointer-events-none absolute -top-16 left-1/2 -translate-x-1/2 h-32 w-32 rounded-full bg-destructive/15 blur-[60px]" />

          <div className="relative z-10 flex flex-col items-center gap-3">
            <div className="relative mb-1">
              <div className="absolute inset-0 rounded-xl bg-destructive/20 blur-lg animate-pulse" />
              <div className="relative flex h-14 w-14 items-center justify-center rounded-xl bg-destructive/10 border border-destructive/30">
                <AlertCircle className="h-7 w-7 text-destructive" />
              </div>
            </div>

            <h3 className="text-lg font-bold text-foreground">Failed to Load Quotes</h3>
            <p className="text-sm text-muted-foreground max-w-sm">{error}</p>

            <button
              onClick={fetchQuotes}
              className="mt-2 inline-flex items-center gap-2 px-5 py-2.5 rounded-xl font-semibold text-sm gradient-primary text-primary-foreground shadow-glow hover:shadow-[0_0_25px_hsl(var(--primary)/0.5)] hover:scale-[1.03] active:scale-[0.97] transition-all duration-300"
            >
              <RefreshCw className="h-4 w-4" />
              Try Again
            </button>
          </div>
        </div>
      )}

      {/* Quotes List */}
      {!loading && !needsAuth && !error && (
        <>
          {quotes.length === 0 ? (
            <div className="py-6 w-full">
              <div className="group relative w-full rounded-3xl bg-gradient-to-b from-card/95 via-card/80 to-card/95 backdrop-blur-2xl border border-slate-300 dark:border-border/80 p-10 sm:p-16 text-center shadow-[0_10px_35px_rgba(15,23,42,0.10)] dark:shadow-[0_20px_60px_rgba(0,0,0,0.35)] transition-all duration-500 hover:border-primary/50 hover:shadow-[0_0_45px_hsl(var(--primary)/0.2)] overflow-hidden">
                <div className="pointer-events-none absolute -top-24 -left-24 h-64 w-64 rounded-full bg-primary/20 blur-[80px] transition-all duration-700 group-hover:bg-primary/30 group-hover:scale-125 opacity-60" />
                <div className="pointer-events-none absolute -bottom-24 -right-24 h-64 w-64 rounded-full bg-accent/20 blur-[80px] transition-all duration-700 group-hover:bg-accent/30 group-hover:scale-125 opacity-40" />
                <div className="absolute inset-0 bg-[linear-gradient(to_right,#8080800a_1px,transparent_1px),linear-gradient(to_bottom,#8080800a_1px,transparent_1px)] bg-[size:24px_24px] pointer-events-none opacity-50" />

                <div className="relative z-10 flex flex-col items-center">
                  <div className="relative mb-6">
                    <div className="absolute inset-0 rounded-2xl bg-primary/20 blur-xl transition-all duration-500 group-hover:bg-primary/40" />
                    <div className="relative flex h-20 w-20 items-center justify-center rounded-2xl bg-gradient-to-br from-card via-card/90 to-secondary border border-primary/30 shadow-[0_0_25px_hsl(var(--primary)/0.15)] transition-transform duration-500">
                      <FileText className="h-9 w-9 text-primary drop-shadow-[0_0_10px_hsl(var(--primary)/0.5)] transition-transform duration-300" />
                    </div>
                  </div>

                  <h3 className="text-2xl font-extrabold text-foreground tracking-tight mb-2 bg-gradient-to-r from-foreground via-foreground to-primary/80 bg-clip-text">
                    No Quotes Yet
                  </h3>
                  <p className="text-sm text-muted-foreground mb-8 max-w-2xl leading-relaxed font-sans">
                    Nothing here yet — quotes our team prices and sends you for review will show
                    up on this page. Placed an order yourself instead?{' '}
                    <Link to="/orders" className="text-primary hover:underline">Check My Orders.</Link>
                  </p>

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
              {quotes.map((quote, index) => {
                const isExpired = quote.expiresAt ? new Date(quote.expiresAt) < new Date() : false;
                const status = isExpired && quote.status === 'sent' ? 'expired' : quote.status;
                const statusInfo = STATUS_CONFIG[status] ?? {
                  label: status ? status.charAt(0).toUpperCase() + status.slice(1).replace(/_/g, ' ') : 'Pending',
                  color: 'bg-muted text-muted-foreground',
                  icon: Clock,
                };
                const StatusIcon = statusInfo.icon;
                const total = quote.calculatedPrice * quote.quantity + quote.taxAmount + quote.shippingPrice;
                // folderPath's last segment is a content hash; only show the resolved name.
                const fileName = quote.fileName || 'Part Model';

                return (
                  <div
                    key={quote.id}
                    className="card-industrial overflow-hidden animate-fade-in group hover:border-primary/50 hover:shadow-elevated hover:-translate-y-1 hover:scale-[1.002] transition-all duration-500 dark:hover:shadow-[0_0_30px_hsl(var(--primary)/0.1)]"
                    style={{ animationDelay: `${index * 50}ms` }}
                  >
                    <div className="p-5">
                      <div className="flex items-start gap-4">
                        <div className="h-12 w-12 rounded-xl bg-primary/10 flex items-center justify-center shrink-0">
                          <Package className="h-5 w-5 text-primary" />
                        </div>

                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-3 flex-wrap">
                            <p className="font-mono text-base font-semibold text-foreground truncate" title={fileName}>
                              {fileName}
                            </p>
                            <span className={cn('px-2.5 py-0.5 rounded-full text-xs font-medium flex items-center gap-1', statusInfo.color)}>
                              <StatusIcon className="h-3 w-3" />
                              {statusInfo.label}
                            </span>
                          </div>

                          <div className="mt-1 flex items-center gap-4 text-xs text-muted-foreground flex-wrap">
                            <span>{quote.material?.name || 'Material'}{quote.color ? ` · ${quote.color}` : ''} × {quote.quantity}</span>
                            <span className="flex items-center gap-1">
                              <Calendar className="h-3 w-3" />
                              Sent {formatDate(quote.createdAt)}
                            </span>
                            {status === 'sent' && quote.expiresAt && (
                              <span>
                                Valid until {formatDate(quote.expiresAt)}
                              </span>
                            )}
                          </div>
                        </div>

                        <div className="text-right shrink-0">
                          <p className="font-mono text-xl font-bold text-foreground">
                            {formatINR(total, false)}
                          </p>
                          <p className="text-xs text-muted-foreground">incl. GST</p>

                          <button
                            onClick={() => navigate(`/quote/${quote.id}`)}
                            className="btn-primary mt-3 text-sm inline-flex"
                          >
                            {status === 'sent' ? 'Review Quote' : status === 'accepted' && onlinePayments ? 'View / Pay' : 'View Quote'}
                            <ArrowRight className="h-3.5 w-3.5" />
                          </button>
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
