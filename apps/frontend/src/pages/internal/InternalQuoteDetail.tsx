import { useState, useEffect } from 'react';
import { useParams, Link, useNavigate } from 'react-router-dom';
import {
  FileText, User, Building2, Mail, Calendar, Clock,
  Send, Edit3, Download, ArrowLeft, Package, DollarSign,
  MessageSquare, ChevronDown, ChevronUp, Calculator,
  Loader2, AlertCircle, CheckCircle, RefreshCw,
} from 'lucide-react';
import { cn } from '@/lib/utils';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

// ── Types ────────────────────────────────────────────────────────────────────

interface LineItem {
  id: string;
  label?: string;
  color?: string;
  quantity: number;
  calculatedPrice: number;
  finalPrice: number;
  margin?: number;
  marginPercent?: number;
  materialCost?: number;
  machineTimeCost?: number;
  supportCost?: number;
  material?: { name: string };
  file?: { originalName: string; volumeMm3?: number };
  infillOption?: { percent: number; label: string };
  precisionOption?: { layerHeightMm: number; label: string };
}

interface Quote {
  id: string;
  status: string;
  subtotal: number;
  totalAmount: number;
  taxAmount: number;
  discountAmount: number;
  internalNotes?: string;
  customerNotes?: string;
  createdAt: string;
  updatedAt: string;
  validUntil: string;
  customer: {
    id: string;
    name: string;
    email: string;
    company?: string;
    phone?: string;
  } | null;
  createdBy: { name: string } | null;
  lineItems: LineItem[];
}

// ── Status config ────────────────────────────────────────────────────────────

const statusConfig: Record<string, { label: string; color: string }> = {
  draft:          { label: 'Draft',          color: 'bg-muted text-muted-foreground' },
  pending_review: { label: 'Pending Review', color: 'bg-amber-500/10 text-amber-500' },
  approved:       { label: 'Approved',       color: 'bg-blue-500/10 text-blue-500' },
  sent:           { label: 'Sent',           color: 'bg-purple-500/10 text-purple-500' },
  accepted:       { label: 'Accepted',       color: 'bg-success/10 text-success' },
  rejected:       { label: 'Rejected',       color: 'bg-destructive/10 text-destructive' },
  expired:        { label: 'Expired',        color: 'bg-muted text-muted-foreground' },
};

// ── Component ────────────────────────────────────────────────────────────────

export default function InternalQuoteDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();

  const [quote, setQuote]               = useState<Quote | null>(null);
  const [loading, setLoading]           = useState(true);
  const [error, setError]               = useState<string | null>(null);
  const [calculating, setCalculating]   = useState(false);
  const [sending, setSending]           = useState(false);
  const [calcResult, setCalcResult]     = useState<string | null>(null);
  const [expandedItems, setExpandedItems] = useState<Set<string>>(new Set());

  // ── Fetch quote ────────────────────────────────────────────────────────────
  const fetchQuote = async () => {
    if (!id) return;
    try {
      setLoading(true);
      setError(null);
      const res = await fetch(`${BACKEND}/api/quotes/${id}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setQuote(data);
    } catch (err: any) {
      setError(err.message || 'Failed to load quote');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { fetchQuote(); }, [id]);

  // ── Calculate ──────────────────────────────────────────────────────────────
  const handleCalculate = async () => {
    if (!id) return;
    try {
      setCalculating(true);
      setCalcResult(null);
      const res = await fetch(`${BACKEND}/api/quotes/${id}/calculate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setCalcResult('Calculation complete! Prices updated.');
      await fetchQuote(); // Refresh data
    } catch (err: any) {
      setCalcResult(`Error: ${err.message}`);
    } finally {
      setCalculating(false);
    }
  };

  // ── Send to Customer ───────────────────────────────────────────────────────
  const handleSend = async () => {
    if (!id) return;
    try {
      setSending(true);
      const res = await fetch(`${BACKEND}/api/quotes/${id}/send`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      await fetchQuote();
    } catch (err: any) {
      alert(`Failed to send: ${err.message}`);
    } finally {
      setSending(false);
    }
  };

  // ── Toggle item expand ─────────────────────────────────────────────────────
  const toggleItemExpand = (itemId: string) => {
    const next = new Set(expandedItems);
    if (next.has(itemId)) next.delete(itemId);
    else next.add(itemId);
    setExpandedItems(next);
  };

  // ── Derived values ─────────────────────────────────────────────────────────
  const quoteNumber = (q: Quote) => `Q-${q.id.slice(0, 8).toUpperCase()}`;
  const partsTotal  = (q: Quote) => q.lineItems.reduce((s, i) => s + i.finalPrice, 0);
  const totalMargin = (q: Quote) => q.lineItems.reduce((s, i) => s + (i.margin || 0), 0);
  const marginPct   = (q: Quote) =>
    q.subtotal > 0 ? Math.round((totalMargin(q) / q.subtotal) * 100) : 0;

  // ── Loading / Error states ─────────────────────────────────────────────────
  if (loading) {
    return (
      <div className="flex items-center justify-center h-64 gap-3 text-muted-foreground">
        <Loader2 className="h-6 w-6 animate-spin" />
        Loading quote…
      </div>
    );
  }

  if (error || !quote) {
    return (
      <div className="max-w-2xl mx-auto text-center py-16">
        <div className="mx-auto h-20 w-20 rounded-2xl bg-muted flex items-center justify-center mb-6">
          <AlertCircle className="h-10 w-10 text-muted-foreground" />
        </div>
        <h1 className="text-2xl font-bold text-foreground">Quote Not Found</h1>
        <p className="text-muted-foreground mt-2">{error || 'This quote doesn\'t exist'}</p>
        <button onClick={() => navigate('/internal/quotes')} className="btn-primary mt-6">
          View All Quotes
        </button>
      </div>
    );
  }

  const sc = statusConfig[quote.status] || statusConfig.draft;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="animate-fade-in">
          <Link
            to="/internal/quotes"
            className="text-sm text-muted-foreground hover:text-foreground flex items-center gap-1 mb-2"
          >
            <ArrowLeft className="h-3 w-3" />
            Back to Quotes
          </Link>
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <FileText className="h-5 w-5 text-primary" />
            </div>
            <div>
              <div className="flex items-center gap-3">
                <h1 className="text-2xl font-bold text-foreground font-mono">
                  {quoteNumber(quote)}
                </h1>
                <span className={cn('px-3 py-1 rounded-full text-xs font-medium', sc.color)}>
                  {sc.label}
                </span>
              </div>
              <p className="text-sm text-muted-foreground">
                Created {new Date(quote.createdAt).toLocaleDateString()} by{' '}
                {quote.createdBy?.name || 'Internal User'}
              </p>
            </div>
          </div>
        </div>

        <div className="flex gap-3">
          <button className="btn-secondary">
            <Edit3 className="h-4 w-4" />
            Edit
          </button>
          <button className="btn-secondary">
            <Download className="h-4 w-4" />
            Export PDF
          </button>
          <button
            onClick={handleSend}
            disabled={sending || quote.status === 'sent'}
            className="btn-primary disabled:opacity-60 disabled:cursor-not-allowed"
          >
            {sending ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : quote.status === 'sent' ? (
              <CheckCircle className="h-4 w-4" />
            ) : (
              <Send className="h-4 w-4" />
            )}
            {quote.status === 'sent' ? 'Sent' : 'Send to Customer'}
          </button>
        </div>
      </div>

      {/* Calc result banner */}
      {calcResult && (
        <div className={cn(
          'flex items-center gap-3 px-4 py-3 rounded-lg text-sm font-medium',
          calcResult.startsWith('Error')
            ? 'bg-destructive/10 text-destructive border border-destructive/20'
            : 'bg-success/10 text-success border border-success/20'
        )}>
          {calcResult.startsWith('Error') ? (
            <AlertCircle className="h-4 w-4 shrink-0" />
          ) : (
            <CheckCircle className="h-4 w-4 shrink-0" />
          )}
          {calcResult}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Main Content */}
        <div className="lg:col-span-2 space-y-6">

          {/* Customer Info */}
          <div className="card-industrial p-5">
            <h2 className="font-semibold text-foreground mb-4 flex items-center gap-2">
              <User className="h-4 w-4 text-primary" />
              Customer
            </h2>
            {quote.customer ? (
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="flex items-center gap-3">
                  <User className="h-4 w-4 text-muted-foreground" />
                  <div>
                    <p className="text-sm font-medium text-foreground">{quote.customer.name}</p>
                    <p className="text-xs text-muted-foreground">Contact</p>
                  </div>
                </div>
                {quote.customer.company && (
                  <div className="flex items-center gap-3">
                    <Building2 className="h-4 w-4 text-muted-foreground" />
                    <div>
                      <p className="text-sm font-medium text-foreground">{quote.customer.company}</p>
                      <p className="text-xs text-muted-foreground">Company</p>
                    </div>
                  </div>
                )}
                <div className="flex items-center gap-3">
                  <Mail className="h-4 w-4 text-muted-foreground" />
                  <div>
                    <p className="text-sm font-medium text-foreground">{quote.customer.email}</p>
                    <p className="text-xs text-muted-foreground">Email</p>
                  </div>
                </div>
                <div className="flex items-center gap-3">
                  <Calendar className="h-4 w-4 text-muted-foreground" />
                  <div>
                    <p className="text-sm font-medium text-foreground">
                      {new Date(quote.validUntil).toLocaleDateString()}
                    </p>
                    <p className="text-xs text-muted-foreground">Valid Until</p>
                  </div>
                </div>
              </div>
            ) : (
              <p className="text-sm text-muted-foreground">No customer assigned</p>
            )}
          </div>

          {/* Quote Line Items */}
          <div className="card-industrial overflow-hidden">
            <div className="p-4 border-b border-border">
              <h2 className="font-semibold text-foreground flex items-center gap-2">
                <Package className="h-4 w-4 text-primary" />
                Items ({quote.lineItems.length})
              </h2>
            </div>

            <div className="divide-y divide-border">
              {quote.lineItems.length === 0 ? (
                <div className="p-8 text-center text-muted-foreground text-sm">
                  No line items yet
                </div>
              ) : (
                quote.lineItems.map((item) => {
                  const fileName = item.file?.originalName || item.label || 'Part';
                  const material = item.material?.name;
                  const infill = item.infillOption?.percent;
                  const volCm3 = item.file?.volumeMm3
                    ? (item.file.volumeMm3 / 1000).toFixed(1)
                    : null;

                  return (
                    <div key={item.id}>
                      <div
                        className="p-4 hover:bg-muted/30 cursor-pointer transition-colors"
                        onClick={() => toggleItemExpand(item.id)}
                      >
                        <div className="flex items-center gap-4">
                          <div className="h-12 w-12 rounded-lg bg-muted flex items-center justify-center shrink-0">
                            <Package className="h-5 w-5 text-muted-foreground" />
                          </div>
                          <div className="flex-1 min-w-0">
                            <p className="font-mono text-sm font-medium text-foreground truncate">
                              {fileName}
                            </p>
                            <p className="text-xs text-muted-foreground">
                              {[
                                material,
                                item.color,
                                infill != null ? `${infill}% infill` : null,
                                volCm3 ? `${volCm3} cm³` : null,
                              ]
                                .filter(Boolean)
                                .join(' • ')}
                            </p>
                          </div>
                          <div className="text-right">
                            <p className="font-mono font-semibold text-foreground">
                              ₹{item.finalPrice.toLocaleString()}
                            </p>
                            <p className="text-xs text-muted-foreground">Qty: {item.quantity}</p>
                          </div>
                          {expandedItems.has(item.id) ? (
                            <ChevronUp className="h-4 w-4 text-muted-foreground" />
                          ) : (
                            <ChevronDown className="h-4 w-4 text-muted-foreground" />
                          )}
                        </div>
                      </div>

                      {/* Expanded cost breakdown */}
                      {expandedItems.has(item.id) && (
                        <div className="px-4 pb-4">
                          <div className="p-4 rounded-lg bg-slate-900 border border-slate-800">
                            <div className="grid gap-4 sm:grid-cols-2">
                              <div>
                                <p className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                                  Cost Breakdown
                                </p>
                                <div className="font-mono text-xs space-y-1">
                                  {item.materialCost != null && (
                                    <div className="flex justify-between">
                                      <span className="text-slate-500">material</span>
                                      <span className="text-emerald-400">₹{item.materialCost.toFixed(0)}</span>
                                    </div>
                                  )}
                                  {item.machineTimeCost != null && (
                                    <div className="flex justify-between">
                                      <span className="text-slate-500">machine time</span>
                                      <span className="text-emerald-400">₹{item.machineTimeCost.toFixed(0)}</span>
                                    </div>
                                  )}
                                  {item.supportCost != null && (
                                    <div className="flex justify-between">
                                      <span className="text-slate-500">support</span>
                                      <span className="text-emerald-400">₹{item.supportCost.toFixed(0)}</span>
                                    </div>
                                  )}
                                </div>
                              </div>
                              <div>
                                <p className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                                  Margin
                                </p>
                                <div className="font-mono text-xs space-y-1">
                                  {item.margin != null && (
                                    <div className="flex justify-between">
                                      <span className="text-slate-500">margin</span>
                                      <span className="text-yellow-400">
                                        ₹{item.margin.toFixed(0)}{' '}
                                        {item.marginPercent != null && `(${item.marginPercent.toFixed(0)}%)`}
                                      </span>
                                    </div>
                                  )}
                                  <div className="flex justify-between pt-1 border-t border-slate-800">
                                    <span className="text-slate-500">unit price</span>
                                    <span className="text-cyan-400">₹{item.calculatedPrice.toFixed(0)}</span>
                                  </div>
                                  <div className="flex justify-between">
                                    <span className="text-slate-500">total (×{item.quantity})</span>
                                    <span className="text-cyan-400">₹{item.finalPrice.toFixed(0)}</span>
                                  </div>
                                </div>
                              </div>
                            </div>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </div>

          {/* Notes */}
          {(quote.internalNotes || quote.customerNotes) && (
            <div className="grid gap-4 sm:grid-cols-2">
              {quote.internalNotes && (
                <div className="card-industrial p-4">
                  <h3 className="text-sm font-medium text-foreground flex items-center gap-2 mb-2">
                    <MessageSquare className="h-4 w-4 text-amber-500" />
                    Internal Notes
                  </h3>
                  <p className="text-sm text-muted-foreground">{quote.internalNotes}</p>
                </div>
              )}
              {quote.customerNotes && (
                <div className="card-industrial p-4">
                  <h3 className="text-sm font-medium text-foreground flex items-center gap-2 mb-2">
                    <MessageSquare className="h-4 w-4 text-primary" />
                    Customer Notes
                  </h3>
                  <p className="text-sm text-muted-foreground">{quote.customerNotes}</p>
                </div>
              )}
            </div>
          )}

          {/* Timestamps */}
          <div className="card-industrial p-5">
            <h2 className="font-semibold text-foreground mb-4 flex items-center gap-2">
              <Clock className="h-4 w-4 text-primary" />
              Timeline
            </h2>
            <div className="space-y-3">
              <div className="flex items-start gap-3">
                <div className="h-6 w-6 rounded-full bg-muted flex items-center justify-center shrink-0 mt-0.5">
                  <span className="text-xs font-mono">v1</span>
                </div>
                <div>
                  <p className="text-sm text-foreground">Quote created</p>
                  <p className="text-xs text-muted-foreground">
                    {quote.createdBy?.name || 'Internal User'} •{' '}
                    {new Date(quote.createdAt).toLocaleString()}
                  </p>
                </div>
              </div>
              {quote.status !== 'draft' && (
                <div className="flex items-start gap-3">
                  <div className="h-6 w-6 rounded-full bg-muted flex items-center justify-center shrink-0 mt-0.5">
                    <span className="text-xs font-mono">v2</span>
                  </div>
                  <div>
                    <p className="text-sm text-foreground">Status updated to {sc.label}</p>
                    <p className="text-xs text-muted-foreground">
                      {new Date(quote.updatedAt).toLocaleString()}
                    </p>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Sidebar — Quote Summary */}
        <div className="space-y-4">
          <div className="card-industrial p-5 space-y-4 sticky top-6">
            <h2 className="font-semibold text-foreground">Quote Summary</h2>

            <div className="space-y-3 text-sm">
              <div className="flex justify-between">
                <span className="text-muted-foreground">Parts ({quote.lineItems.length})</span>
                <span className="font-mono">₹{partsTotal(quote).toLocaleString()}</span>
              </div>
              <div className="flex justify-between pt-2 border-t border-border">
                <span className="text-muted-foreground">Subtotal</span>
                <span className="font-mono font-medium">₹{quote.subtotal.toLocaleString()}</span>
              </div>
              {quote.discountAmount > 0 && (
                <div className="flex justify-between text-success">
                  <span>Discount</span>
                  <span className="font-mono">-₹{quote.discountAmount.toLocaleString()}</span>
                </div>
              )}
              <div className="flex justify-between">
                <span className="text-muted-foreground">GST (18%)</span>
                <span className="font-mono">₹{quote.taxAmount.toLocaleString()}</span>
              </div>
              {totalMargin(quote) > 0 && (
                <div className="flex justify-between text-success">
                  <span>Margin</span>
                  <span className="font-mono">
                    ₹{totalMargin(quote).toLocaleString()} ({marginPct(quote)}%)
                  </span>
                </div>
              )}
            </div>

            <div className="pt-4 border-t border-border">
              <div className="flex justify-between items-center">
                <span className="font-semibold text-foreground">Total</span>
                <span className="font-mono font-bold text-2xl text-foreground">
                  ₹{quote.totalAmount.toLocaleString()}
                </span>
              </div>
            </div>

            {/* Action buttons */}
            <div className="space-y-2 pt-4">
              {/* Calculate button — replaces "Approve Quote" */}
              <button
                onClick={handleCalculate}
                disabled={calculating}
                className="w-full btn-primary disabled:opacity-60 disabled:cursor-not-allowed"
              >
                {calculating ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Calculator className="h-4 w-4" />
                )}
                {calculating ? 'Calculating…' : 'Calculate'}
              </button>

              <button className="w-full btn-secondary">
                <Edit3 className="h-4 w-4" />
                Edit Quote
              </button>

              <button
                onClick={handleSend}
                disabled={sending || quote.status === 'sent'}
                className="w-full btn-secondary disabled:opacity-60 disabled:cursor-not-allowed"
              >
                {sending ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : quote.status === 'sent' ? (
                  <CheckCircle className="h-4 w-4" />
                ) : (
                  <Send className="h-4 w-4" />
                )}
                {quote.status === 'sent' ? 'Already Sent' : 'Send to Customer'}
              </button>

              <button
                onClick={fetchQuote}
                className="w-full btn-secondary text-xs text-muted-foreground"
              >
                <RefreshCw className="h-3 w-3" />
                Refresh
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
