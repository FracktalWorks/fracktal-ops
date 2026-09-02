import { useEffect, useState } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { toast } from '@/hooks/use-toast';
import { getAuthHeaders } from '@/lib/api';
import { openRazorpayCheckout, pollForOrderPaid } from '@/lib/razorpay';
import axios from 'axios';
import {
  FileText,
  Package,
  CheckCircle,
  XCircle,
  Clock,
  ArrowLeft,
  Calendar,
  Loader2,
  AlertCircle,
  CreditCard,
} from 'lucide-react';
import { cn } from '@/lib/utils';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

interface QuoteLineItem {
  id: string;
  status: 'draft' | 'sent' | 'accepted' | 'rejected';
  quantity: number;
  color?: string;
  calculatedPrice: number;
  taxAmount: number;
  shippingPrice: number;
  folderPath?: string;
  createdAt: string;
  expiresAt?: string;
  material?: { id: string; name: string };
  process?: { id: string; name: string };
  order?: { id: string; orderNumber: string; status: string };
  customer?: { name?: string; email?: string; phone?: string };
}

// This page shows a single priced part (QuoteLineItem), not a multi-part
// "quote" bundle -- there is no parent Quote entity yet (see
// docs/TEAM-TASKS.md's "No parent Quote entity" finding). Adapting the UI
// to that reality rather than pretending otherwise until that's built.
export default function QuoteDetailPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [quote, setQuote] = useState<QuoteLineItem | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [acting, setActing] = useState(false);
  const [paying, setPaying] = useState(false);

  const fetchQuote = async () => {
    if (!id) return;
    try {
      setLoading(true);
      setError(null);
      const res = await fetch(`${BACKEND}/api/quotes/${id}`, { headers: getAuthHeaders() });
      if (res.status === 403) throw new Error('You need to be logged in to view this quote.');
      if (res.status === 404) throw new Error('This quote does not exist or has expired.');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setQuote(await res.json());
    } catch (err: any) {
      setError(err.message || 'Failed to load this quote.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { fetchQuote(); }, [id]);

  const updateStatus = async (target: 'accepted' | 'rejected') => {
    if (!id) return;
    try {
      setActing(true);
      const res = await fetch(`${BACKEND}/api/quotes/${id}/status`, {
        method: 'PATCH',
        headers: { ...getAuthHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({ status: target }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `HTTP ${res.status}`);
      }
      const updated = await res.json();
      setQuote(updated);
      toast({
        title: target === 'accepted' ? 'Quote Approved' : 'Quote Rejected',
        description: target === 'accepted'
          ? 'Your order has been created. Our team will be in touch shortly.'
          : 'The quote has been rejected.',
      });
      if (target === 'rejected') navigate('/quotes');
    } catch (err: any) {
      toast({
        title: 'Something went wrong',
        description: err.message || 'Could not update this quote. Please try again.',
        variant: 'destructive',
      });
    } finally {
      setActing(false);
    }
  };

  const payForOrder = async () => {
    if (!quote?.order?.id) return;
    const orderId = quote.order.id;
    try {
      setPaying(true);
      const { data: intent } = await axios.post(
        `${BACKEND}/orders/${orderId}/payment-intent`,
        {},
        { headers: getAuthHeaders() },
      );

      await openRazorpayCheckout(intent, {
        name: quote.customer?.name,
        email: quote.customer?.email,
        contact: quote.customer?.phone,
      });

      const confirmed = await pollForOrderPaid(orderId, BACKEND);
      if (confirmed) {
        toast({ title: 'Payment received', description: 'Your order is confirmed.' });
        await fetchQuote();
      } else {
        toast({
          title: 'Payment received — confirming',
          description: "We're confirming your payment with the bank. This page will update once it's done.",
        });
      }
    } catch (err: any) {
      toast({
        title: 'Payment not completed',
        description: err?.message === 'Payment cancelled'
          ? 'Payment was cancelled. You can retry any time from this page.'
          : 'Something went wrong starting payment. Please try again.',
        variant: 'destructive',
      });
    } finally {
      setPaying(false);
    }
  };

  if (loading) {
    return (
      <div className="max-w-2xl mx-auto text-center py-16">
        <Loader2 className="h-8 w-8 animate-spin mx-auto text-muted-foreground" />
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
        <p className="text-muted-foreground mt-2">{error || "This quote doesn't exist or has expired"}</p>
        <button onClick={() => navigate('/quotes')} className="btn-primary mt-6">
          View All Quotes
        </button>
      </div>
    );
  }

  const isExpired = quote.expiresAt ? new Date(quote.expiresAt) < new Date() : false;
  const daysRemaining = quote.expiresAt
    ? Math.ceil((new Date(quote.expiresAt).getTime() - Date.now()) / (1000 * 60 * 60 * 24))
    : null;

  const statusConfig = {
    draft: { label: 'Draft', color: 'bg-muted text-muted-foreground', icon: Clock },
    sent: { label: 'Pending Review', color: 'bg-amber-500/10 text-amber-500', icon: Clock },
    accepted: { label: 'Approved', color: 'bg-success/10 text-success', icon: CheckCircle },
    rejected: { label: 'Rejected', color: 'bg-destructive/10 text-destructive', icon: XCircle },
    expired: { label: 'Expired', color: 'bg-muted text-muted-foreground', icon: Clock },
  };

  const status = isExpired && quote.status === 'sent' ? 'expired' : quote.status;
  const statusInfo = statusConfig[status];
  const StatusIcon = statusInfo.icon;

  const subtotal = quote.calculatedPrice * quote.quantity;
  const total = subtotal + quote.taxAmount + quote.shippingPrice;

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div className="flex items-center justify-between">
        <div className="animate-fade-in">
          <Link
            to="/quotes"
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
                  {quote.folderPath?.split('/').pop() || 'Quote'}
                </h1>
                <span
                  className={cn(
                    'px-3 py-1 rounded-full text-xs font-medium flex items-center gap-1',
                    statusInfo.color
                  )}
                >
                  <StatusIcon className="h-3 w-3" />
                  {statusInfo.label}
                </span>
              </div>
              <p className="text-sm text-muted-foreground">
                Created {new Date(quote.createdAt).toLocaleDateString()}
              </p>
            </div>
          </div>
        </div>
      </div>

      {status === 'sent' && !isExpired && daysRemaining !== null && daysRemaining <= 7 && (
        <div className="p-4 rounded-lg bg-amber-500/10 border border-amber-500/20 flex items-center gap-3">
          <Clock className="h-5 w-5 text-amber-500" />
          <div>
            <p className="font-medium text-amber-500">Quote expires soon</p>
            <p className="text-sm text-amber-500/80">
              This quote is valid for {daysRemaining} more day{daysRemaining !== 1 ? 's' : ''}
            </p>
          </div>
        </div>
      )}

      {isExpired && (
        <div className="p-4 rounded-lg bg-destructive/10 border border-destructive/20 flex items-center gap-3">
          <XCircle className="h-5 w-5 text-destructive" />
          <div>
            <p className="font-medium text-destructive">Quote has expired</p>
            <p className="text-sm text-destructive/80">
              Please contact us for an updated quote
            </p>
          </div>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2 space-y-4">
          <div className="card-industrial overflow-hidden">
            <div className="p-4 border-b border-border">
              <h2 className="font-semibold text-foreground">Part</h2>
            </div>
            <div className="p-4 flex items-start gap-4">
              <div className="h-12 w-12 rounded-lg bg-muted flex items-center justify-center shrink-0">
                <Package className="h-5 w-5 text-muted-foreground" />
              </div>
              <div className="flex-1 min-w-0">
                <p className="font-medium text-foreground">
                  {quote.material?.name || 'Material'}{quote.color ? ` · ${quote.color}` : ''}
                </p>
                {quote.process?.name && (
                  <p className="text-xs text-muted-foreground mt-0.5">{quote.process.name}</p>
                )}
              </div>
              <div className="text-right">
                <p className="font-mono font-semibold text-foreground">
                  ₹{subtotal.toLocaleString()}
                </p>
                <p className="text-xs text-muted-foreground">
                  ₹{quote.calculatedPrice.toLocaleString()} × {quote.quantity}
                </p>
              </div>
            </div>
          </div>
        </div>

        <div className="space-y-4">
          <div className="card-industrial p-5 space-y-4 sticky top-6">
            <h2 className="font-semibold text-foreground">Quote Summary</h2>

            <div className="space-y-3 text-sm">
              <div className="flex justify-between">
                <span className="text-muted-foreground">Subtotal</span>
                <span className="font-mono text-foreground">₹{subtotal.toLocaleString()}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">GST (18%)</span>
                <span className="font-mono text-foreground">₹{quote.taxAmount.toLocaleString()}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">Shipping</span>
                <span className="font-mono text-foreground">₹{quote.shippingPrice.toLocaleString()}</span>
              </div>
            </div>

            <div className="pt-4 border-t border-border">
              <div className="flex justify-between items-center">
                <span className="font-semibold text-foreground">Total</span>
                <span className="font-mono font-bold text-2xl text-foreground">
                  ₹{total.toLocaleString()}
                </span>
              </div>
            </div>

            {quote.expiresAt && (
              <div className="flex items-center gap-2 text-sm text-muted-foreground pt-2">
                <Calendar className="h-4 w-4" />
                <span>Valid until {new Date(quote.expiresAt).toLocaleDateString()}</span>
              </div>
            )}

            {status === 'sent' && !isExpired && (
              <div className="space-y-2 pt-4">
                <button onClick={() => updateStatus('accepted')} disabled={acting} className="w-full btn-primary">
                  {acting ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle className="h-4 w-4" />}
                  Approve Quote
                </button>
                <button onClick={() => updateStatus('rejected')} disabled={acting} className="w-full btn-secondary">
                  <XCircle className="h-4 w-4" />
                  Reject Quote
                </button>
              </div>
            )}

            {status === 'accepted' && quote.order?.status === 'paid' && (
              <div className="p-3 rounded-lg bg-success/10 text-center">
                <CheckCircle className="h-6 w-6 text-success mx-auto mb-1" />
                <p className="text-sm font-medium text-success">Payment Received</p>
                <p className="text-xs text-success/80">
                  Order {quote.order.orderNumber} is confirmed — our team will be in touch shortly.
                </p>
              </div>
            )}

            {status === 'accepted' && quote.order?.id && quote.order.status !== 'paid' && (
              <div className="space-y-2 pt-2">
                <button onClick={payForOrder} disabled={paying} className="w-full btn-primary">
                  {paying ? <Loader2 className="h-4 w-4 animate-spin" /> : <CreditCard className="h-4 w-4" />}
                  Pay ₹{total.toLocaleString()}
                </button>
                <p className="text-xs text-muted-foreground text-center">
                  Order {quote.order.orderNumber} — payment required to start production
                </p>
              </div>
            )}

            {status === 'accepted' && !quote.order?.id && (
              <div className="p-3 rounded-lg bg-success/10 text-center">
                <CheckCircle className="h-6 w-6 text-success mx-auto mb-1" />
                <p className="text-sm font-medium text-success">Quote Approved</p>
                <p className="text-xs text-success/80">Our team will contact you shortly</p>
              </div>
            )}

            {status === 'rejected' && (
              <div className="p-3 rounded-lg bg-muted text-center">
                <XCircle className="h-6 w-6 text-muted-foreground mx-auto mb-1" />
                <p className="text-sm font-medium text-muted-foreground">Quote Rejected</p>
              </div>
            )}
          </div>

          <div className="card-industrial p-4">
            <h3 className="text-sm font-medium text-foreground mb-2">Questions?</h3>
            <p className="text-xs text-muted-foreground">
              Contact our team for any questions about this quote.
            </p>
            <a
              href="mailto:quotes@fracktal.in"
              className="text-xs text-primary hover:underline mt-2 block"
            >
              quotes@fracktal.in
            </a>
          </div>
        </div>
      </div>
    </div>
  );
}
