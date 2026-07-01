import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  FileText,
  Clock,
  CheckCircle,
  XCircle,
  Send,
  Plus,
  ArrowRight,
  Search,
  Filter,
  Loader2,
  AlertCircle,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { getAuthHeaders } from '@/lib/api';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

interface QuoteItem {
  id: string;
  customer: { name: string; company?: string; email: string } | null;
  order: { orderNumber: string } | null;
  calculatedPrice: number;
  taxAmount: number;
  shippingPrice: number;
  createdAt: string;
  material: { name: string } | null;
  quantity: number;
}

export default function InternalQuotesList() {
  const [quotes, setQuotes]       = useState<QuoteItem[]>([]);
  const [loading, setLoading]     = useState(true);
  const [error, setError]         = useState<string | null>(null);
  const [search, setSearch]       = useState('');

  useEffect(() => {
    const fetchQuotes = async () => {
      try {
        setLoading(true);
        const res = await fetch(`${BACKEND}/api/quotes/?limit=200`, {
          headers: getAuthHeaders(),
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        setQuotes(data.quotes || []);
      } catch (err: any) {
        setError(err.message || 'Failed to load quote items');
      } finally {
        setLoading(false);
      }
    };
    fetchQuotes();
  }, []);

  const filtered = quotes.filter((q) => {
    if (!search) return true;
    const s = search.toLowerCase();
    return (
      q.id.toLowerCase().includes(s) ||
      q.customer?.name?.toLowerCase().includes(s) ||
      q.customer?.company?.toLowerCase().includes(s)
    );
  });

  // Derive a human-readable quote number from the id (first 8 chars)
  const quoteNumber = (q: QuoteItem) =>
    `QI-${q.id.slice(0, 8).toUpperCase()}`;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="animate-fade-in">
          <div className="flex items-center gap-3 mb-1">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <FileText className="h-5 w-5 text-primary" />
            </div>
            <h1 className="text-3xl font-bold text-foreground">All Quotes</h1>
          </div>
          <p className="text-muted-foreground ml-[52px]">Manage internal quotes</p>
        </div>
        <Link to="/internal/quote/new" className="btn-primary group">
          <Plus className="h-4 w-4" />
          New Quote
          <ArrowRight className="h-4 w-4 opacity-0 -ml-2 group-hover:opacity-100 group-hover:ml-0 transition-all" />
        </Link>
      </div>

      {/* Filters */}
      <div className="flex gap-4">
        <div className="flex-1 relative">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search quotes..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="input-field pl-10"
          />
        </div>
        <button className="btn-secondary">
          <Filter className="h-4 w-4" />
          Filter
        </button>
      </div>

      {/* Stats */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <div className="card-industrial p-4 flex flex-col justify-center">
          <p className="text-2xl font-bold font-mono text-foreground">
            {quotes.length}
          </p>
          <p className="text-sm text-muted-foreground">Total Quote Items</p>
        </div>
      </div>

      {/* Loading / Error */}
      {loading && (
        <div className="card-industrial p-12 flex items-center justify-center gap-3 text-muted-foreground">
          <Loader2 className="h-5 w-5 animate-spin" />
          Loading quotes...
        </div>
      )}

      {!loading && error && (
        <div className="card-industrial p-6 flex items-center gap-3 text-destructive">
          <AlertCircle className="h-5 w-5 shrink-0" />
          <p className="text-sm">{error}</p>
        </div>
      )}

      {/* Quotes Table */}
      {!loading && !error && (
        <div className="card-industrial overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Item ID</th>
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Customer</th>
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Material</th>
                  <th className="text-right p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Total Price</th>
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Created</th>
                  <th className="p-4"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {filtered.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="p-8 text-center text-muted-foreground text-sm">
                      No quotes found
                    </td>
                  </tr>
                ) : (
                  filtered.map((quote, index) => {
                    const sc = statusConfig[quote.status] || statusConfig.draft;
                    const StatusIcon = sc.icon;
                    return (
                      <tr
                        key={quote.id}
                        className="hover:bg-muted/30 transition-colors animate-fade-in"
                        style={{ animationDelay: `${index * 30}ms` }}
                      >
                        <td className="p-4">
                          <Link
                            to={`/internal/quote/${quote.id}`}
                            className="font-mono text-sm font-medium text-foreground hover:text-primary"
                          >
                            {quoteNumber(quote)}
                          </Link>
                        </td>
                        <td className="p-4">
                          <div>
                            <p className="text-sm font-medium text-foreground">
                              {quote.customer?.name || '—'}
                            </p>
                            <p className="text-xs text-muted-foreground">
                              {quote.customer?.company || quote.customer?.email || ''}
                            </p>
                          </div>
                        </td>
                        <td className="p-4">
                          <span className="text-sm font-medium">
                            {quote.material?.name || '—'} (x{quote.quantity})
                          </span>
                        </td>
                        <td className="p-4 text-right">
                          <p className="font-mono font-semibold text-foreground">
                            ₹{(quote.calculatedPrice || 0).toLocaleString()}
                          </p>
                        </td>
                        <td className="p-4">
                          <p className="text-sm text-muted-foreground">
                            {new Date(quote.createdAt).toLocaleDateString()}
                          </p>
                        </td>
                        <td className="p-4">
                          <Link
                            to={`/internal/quote/${quote.id}`}
                            className="text-primary hover:underline text-sm"
                          >
                            View
                          </Link>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
