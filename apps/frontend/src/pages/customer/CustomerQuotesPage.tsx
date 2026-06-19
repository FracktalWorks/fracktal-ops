import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  FileText, Clock, CheckCircle, Send, Calendar,
  ArrowRight, Loader2, AlertCircle, Package, RefreshCw,
} from 'lucide-react';
import { cn } from '@/lib/utils';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

interface Quote {
  id: string;
  status: string;
  subtotal: number;
  totalAmount: number;
  taxAmount: number;
  discountAmount: number;
  createdAt: string;
  validUntil: string;
  internalNotes?: string;
  customerNotes?: string;
  customer: {
    name: string;
    email: string;
    company?: string;
  } | null;
  lineItems: {
    id: string;
    quantity: number;
    finalPrice: number;
    label?: string;
    material?: { name: string };
    file?: { originalName: string };
    color?: string;
  }[];
}

const statusConfig: Record<string, { label: string; color: string; icon: any }> = {
  draft:          { label: 'Draft',          color: 'bg-muted text-muted-foreground',           icon: FileText },
  pending_review: { label: 'Under Review',   color: 'bg-amber-500/10 text-amber-500',           icon: Clock },
  approved:       { label: 'Approved',       color: 'bg-blue-500/10 text-blue-500',             icon: CheckCircle },
  sent:           { label: 'Sent to You',    color: 'bg-primary/10 text-primary',               icon: Send },
  accepted:       { label: 'Accepted',       color: 'bg-success/10 text-success',               icon: CheckCircle },
  rejected:       { label: 'Rejected',       color: 'bg-destructive/10 text-destructive',       icon: FileText },
  expired:        { label: 'Expired',        color: 'bg-muted text-muted-foreground',           icon: Clock },
};

export default function CustomerQuotesPage() {
  const [quotes, setQuotes]   = useState<Quote[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState<string | null>(null);

  const fetchQuotes = async () => {
    try {
      setLoading(true);
      setError(null);
      // Fetch all quotes with status=sent (quotes the internal team has sent to customers)
      const res = await fetch(`${BACKEND}/api/quotes/?status_filter=sent&limit=200`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setQuotes(data.quotes || []);
    } catch (err: any) {
      setError(err.message || 'Failed to load quotes');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { fetchQuotes(); }, []);

  const quoteLabel = (q: Quote) =>
    `Q-${q.id.slice(0, 8).toUpperCase()}`;

  const isExpiringSoon = (q: Quote) => {
    const diff = new Date(q.validUntil).getTime() - Date.now();
    return diff > 0 && diff < 7 * 24 * 60 * 60 * 1000;
  };

  const isExpired = (q: Quote) =>
    new Date(q.validUntil) < new Date() && q.status !== 'accepted';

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
            onClick={fetchQuotes}
            disabled={loading}
            className="btn-secondary text-sm"
          >
            <RefreshCw className={cn('h-4 w-4', loading && 'animate-spin')} />
            Refresh
          </button>
        </div>
        <p className="text-muted-foreground ml-[52px]">
          Quotes sent to you by the Fracktal team
        </p>
      </div>

      {/* Stats */}
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="card-industrial p-4">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-lg bg-primary/10 flex items-center justify-center">
              <Send className="h-5 w-5 text-primary" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground">{quotes.length}</p>
              <p className="text-sm text-muted-foreground">Quotes Received</p>
            </div>
          </div>
        </div>
        <div className="card-industrial p-4">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-lg bg-amber-500/10 flex items-center justify-center">
              <Clock className="h-5 w-5 text-amber-500" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground">
                {quotes.filter((q) => isExpiringSoon(q)).length}
              </p>
              <p className="text-sm text-muted-foreground">Expiring Soon</p>
            </div>
          </div>
        </div>
        <div className="card-industrial p-4">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-lg bg-success/10 flex items-center justify-center">
              <CheckCircle className="h-5 w-5 text-success" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground">
                {quotes.filter((q) => q.status === 'accepted').length}
              </p>
              <p className="text-sm text-muted-foreground">Accepted</p>
            </div>
          </div>
        </div>
      </div>

      {/* Loading */}
      {loading && (
        <div className="card-industrial p-12 flex items-center justify-center gap-3 text-muted-foreground">
          <Loader2 className="h-5 w-5 animate-spin" />
          Loading your quotes…
        </div>
      )}

      {/* Error */}
      {!loading && error && (
        <div className="card-industrial p-6 flex items-center gap-3 text-destructive">
          <AlertCircle className="h-5 w-5 shrink-0" />
          <div>
            <p className="text-sm font-medium">Failed to load quotes</p>
            <p className="text-xs mt-0.5 text-destructive/70">{error}</p>
          </div>
          <button onClick={fetchQuotes} className="ml-auto btn-secondary text-xs">
            Retry
          </button>
        </div>
      )}

      {/* Quotes List */}
      {!loading && !error && (
        <>
          {quotes.length === 0 ? (
            <div className="card-industrial p-12 text-center">
              <div className="mx-auto h-16 w-16 rounded-2xl bg-muted flex items-center justify-center mb-4">
                <FileText className="h-8 w-8 text-muted-foreground" />
              </div>
              <h3 className="text-lg font-semibold text-foreground">No quotes yet</h3>
              <p className="text-muted-foreground mt-1 text-sm">
                When our team sends you a quote, it will appear here.
              </p>
              <Link to="/" className="btn-primary mt-4 inline-flex">
                <Package className="h-4 w-4" />
                Upload Parts
              </Link>
            </div>
          ) : (
            <div className="space-y-3">
              {quotes.map((quote, index) => {
                const expired = isExpired(quote);
                const expiringSoon = !expired && isExpiringSoon(quote);
                const sc = expired
                  ? statusConfig.expired
                  : statusConfig[quote.status] || statusConfig.draft;
                const StatusIcon = sc.icon;
                const itemCount = quote.lineItems?.length || 0;

                return (
                  <div
                    key={quote.id}
                    className="card-industrial overflow-hidden animate-fade-in"
                    style={{ animationDelay: `${index * 50}ms` }}
                  >
                    <div className="p-5">
                      <div className="flex items-start gap-4">
                        {/* Icon */}
                        <div className="h-12 w-12 rounded-xl bg-primary/10 flex items-center justify-center shrink-0">
                          <FileText className="h-5 w-5 text-primary" />
                        </div>

                        {/* Main info */}
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-3 flex-wrap">
                            <p className="font-mono text-base font-semibold text-foreground">
                              {quoteLabel(quote)}
                            </p>
                            <span className={cn(
                              'px-2.5 py-0.5 rounded-full text-xs font-medium flex items-center gap-1',
                              sc.color
                            )}>
                              <StatusIcon className="h-3 w-3" />
                              {expired ? 'Expired' : sc.label}
                            </span>
                            {expiringSoon && (
                              <span className="px-2 py-0.5 rounded-full text-xs font-medium bg-amber-500/10 text-amber-400">
                                Expires soon
                              </span>
                            )}
                          </div>

                          <div className="mt-1 flex items-center gap-4 text-xs text-muted-foreground flex-wrap">
                            <span>{itemCount} item{itemCount !== 1 ? 's' : ''}</span>
                            <span>Created {new Date(quote.createdAt).toLocaleDateString()}</span>
                            <span className="flex items-center gap-1">
                              <Calendar className="h-3 w-3" />
                              Valid until {new Date(quote.validUntil).toLocaleDateString()}
                            </span>
                          </div>

                          {/* Line items preview */}
                          {itemCount > 0 && (
                            <div className="mt-3 flex flex-wrap gap-2">
                              {quote.lineItems.slice(0, 3).map((li) => (
                                <span
                                  key={li.id}
                                  className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-muted text-xs text-muted-foreground"
                                >
                                  <Package className="h-3 w-3" />
                                  {li.file?.originalName || li.label || `Part ×${li.quantity}`}
                                </span>
                              ))}
                              {itemCount > 3 && (
                                <span className="inline-flex items-center px-2 py-1 rounded-md bg-muted text-xs text-muted-foreground">
                                  +{itemCount - 3} more
                                </span>
                              )}
                            </div>
                          )}

                          {/* Customer note */}
                          {quote.customerNotes && (
                            <p className="mt-2 text-xs text-muted-foreground italic line-clamp-1">
                              Note: {quote.customerNotes}
                            </p>
                          )}
                        </div>

                        {/* Price + CTA */}
                        <div className="text-right shrink-0">
                          <p className="font-mono text-xl font-bold text-foreground">
                            ₹{(quote.totalAmount || 0).toLocaleString()}
                          </p>
                          <p className="text-xs text-muted-foreground">incl. GST</p>

                          {!expired && (
                            <Link
                              to={`/quote/${quote.id}`}
                              className="btn-primary mt-3 text-sm inline-flex"
                            >
                              View Quote
                              <ArrowRight className="h-3.5 w-3.5" />
                            </Link>
                          )}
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
