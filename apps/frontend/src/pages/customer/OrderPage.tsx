import { useEffect, useRef, useState } from 'react';
import { formatINR } from '@/lib/money';
import { getCleanModelUrl, withDownloadName } from '@/lib/blobRegistry';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { openRazorpayCheckout, pollForOrderPaid, processPaymentRetry } from '@/lib/razorpay';
import { toast } from '@/hooks/use-toast';
import type { OrderStatus } from '@/types/customer';
import {
  CheckCircle,
  Package,
  Truck,
  Clock,
  Mail,
  Phone,
  MapPin,
  ArrowRight,
  Copy,
  FileText,
  CreditCard,
  Factory,
  Loader2,
  Download,
  ShoppingCart,
  XCircle,
  type LucideIcon
} from 'lucide-react';
import { cn } from '@/lib/utils';
import axios from 'axios';
import { getAuthHeaders, extractErrorMessage, downloadOrderInvoice } from '@/lib/api';
import { formatDateTime } from '@/lib/formatDate';
import { getOrderStatusCopy, type OrderStatusIcon, type OrderStatusTone } from '@/lib/orderStatusCopy';
import { useOnlinePayments, OFFLINE_PAYMENT_NOTE } from '@/lib/checkoutMode';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { DiscardDraftButton } from '@/components/customer/DiscardDraftButton';

// Must match apps/backend/app/services/quote_rejection.py REJECTION_REASONS.
const REJECTION_REASONS: Array<{ code: string; label: string }> = [
  { code: 'price_too_high', label: 'Price too high' },
  { code: 'lead_time_too_long', label: 'Lead time too long' },
  { code: 'requirements_changed', label: 'Requirements changed' },
  { code: 'ordered_elsewhere', label: 'Ordered elsewhere' },
  { code: 'other', label: 'Other' },
];

// The real fulfillment sequence (schema.prisma's OrderStatus). 'paid' sits
// before 'placed' is reached by internal staff, so it's treated as
// equivalent to 'placed' for progress purposes below rather than its own
// node -- it isn't a further-along fulfillment stage, just a payment
// confirmation. 'pending_payment'/'cancelled'/'refunded' are handled as a
// distinct banner instead of a step in this line (see currentStepIndex and
// the render below) since they aren't later points in the same sequence.
const statusSteps: Array<{
  key: OrderStatus;
  label: string;
  icon: typeof CheckCircle;
}> = [
    { key: 'placed', label: 'Order placed', icon: CheckCircle },
    { key: 'confirmed', label: 'Confirmed', icon: FileText },
    { key: 'in_production', label: 'In production', icon: Factory },
    { key: 'quality_check', label: 'Quality check', icon: Package },
    { key: 'ready', label: 'Ready', icon: Package },
    { key: 'shipped', label: 'Shipped', icon: Truck },
    { key: 'delivered', label: 'Delivered', icon: CheckCircle },
  ];


// Header icon and colours for each status (copy lives in lib/orderStatusCopy).
const STATUS_ICONS: Record<OrderStatusIcon, LucideIcon> = {
  stopped: XCircle,
  quote: FileText,
  review: Clock,
  payment: CreditCard,
  production: Factory,
  shipped: Truck,
  delivered: Package,
  placed: CheckCircle,
};

const TONE_CLASSES: Record<OrderStatusTone, { circle: string; icon: string }> = {
  danger: { circle: 'bg-destructive/10', icon: 'text-destructive' },
  info: { circle: 'bg-primary/10', icon: 'text-primary' },
  pending: { circle: 'bg-amber-500/10', icon: 'text-amber-600 dark:text-amber-400' },
  warning: { circle: 'bg-warning/10', icon: 'text-warning' },
  success: { circle: 'bg-success/10', icon: 'text-success' },
};

export default function OrderPage() {
  const onlinePayments = useOnlinePayments();
  const { id } = useParams();
  const navigate = useNavigate();

  const [order, setOrder] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isRetrying, setIsRetrying] = useState(false);
  const [isDownloadingInvoice, setIsDownloadingInvoice] = useState(false);
  const invoiceAbortRef = useRef<AbortController | null>(null);
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      invoiceAbortRef.current?.abort();
    };
  }, []);

  const handleDownloadInvoice = async () => {
    if (!order || isDownloadingInvoice) return;
    const controller = new AbortController();
    invoiceAbortRef.current = controller;
    try {
      setIsDownloadingInvoice(true);
      await downloadOrderInvoice(order.id, order.orderNumber, { signal: controller.signal });
    } catch (err: any) {
      if (err?.code === 'ERR_CANCELED' || err?.name === 'AbortError' || err?.name === 'CanceledError') {
        return;
      }
      toast({
        title: 'Download failed',
        description: extractErrorMessage(err, 'Failed to download order summary. Please try again.'),
        variant: 'destructive',
      });
    } finally {
      if (invoiceAbortRef.current === controller) {
        invoiceAbortRef.current = null;
      }
      if (mountedRef.current) {
        setIsDownloadingInvoice(false);
      }
    }
  };

  const refreshOrder = async () => {
    if (!id) return;
    try {
      const BACKEND = import.meta.env.VITE_BACKEND_URL || '';
      const res = await axios.get(`${BACKEND}/api/customers/orders/${id}`, { headers: getAuthHeaders() });
      if (res?.data) {
        setOrder(res.data);
      }
    } catch {
      // Preserve current order view if a background refresh fails
    }
  };

  const handleRetryPayment = async () => {
    if (!order) return;
    try {
      setIsRetrying(true);
      const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

      await processPaymentRetry(
        order.id,
        `${BACKEND}/api`,
        {
          name: (order as any).billingName || order.customer?.name,
          email: (order as any).contactEmail || order.customer?.email,
          phone: (order as any).contactPhone || order.customer?.phone,
        },
        toast
      );

      // Refresh order state after checkout completes, fails, or is dismissed so UI stays
      // synchronized with backend (e.g. pending_payment vs paid via webhook).
      try {
        const res = await axios.get(`${BACKEND}/api/customers/orders/${order.id}`, { headers: getAuthHeaders() });
        if (res?.data) {
          setOrder(res.data);
        }
      } catch (refreshErr: unknown) {
        toast({
          title: 'Could not refresh order status',
          description: extractErrorMessage(refreshErr) || 'Please refresh the page to confirm your order status.',
          variant: 'destructive',
        });
      }
    } finally {
      setIsRetrying(false);
    }
  };

  const [isApprovingQuote, setIsApprovingQuote] = useState(false);
  const [isRejectingQuote, setIsRejectingQuote] = useState(false);
  const [rejectDialogOpen, setRejectDialogOpen] = useState(false);
  const [rejectCode, setRejectCode] = useState('');
  const [rejectText, setRejectText] = useState('');

  const fetchOrder = async () => {
    if (!id) return;
    try {
      setLoading(true);
      const BACKEND = import.meta.env.VITE_BACKEND_URL || '';
      const res = await axios.get(`${BACKEND}/api/customers/orders/${id}`, { headers: getAuthHeaders() });
      setOrder(res.data);
    } catch (err: any) {
      setError(extractErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchOrder();
  }, [id]);

  const handleApproveQuoteAndPay = async () => {
    if (!order) return;
    try {
      setIsApprovingQuote(true);
      const BACKEND = import.meta.env.VITE_BACKEND_URL || '';
      const res = await fetch(`${BACKEND}/api/customers/orders/${order.id}/approve-quote`, {
        method: 'POST',
        headers: {
          ...getAuthHeaders(),
          'Content-Type': 'application/json',
        },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `HTTP ${res.status}`);
      }
      await refreshOrder();
      if (!onlinePayments) {
        // Online payment paused: staff collect it and record it here.
        toast({ title: 'Quote accepted', description: OFFLINE_PAYMENT_NOTE });
        return;
      }
      toast({
        title: 'Quote accepted',
        description: 'Launching payment checkout...',
      });
      await handleRetryPayment();
    } catch (err: any) {
      toast({
        title: "Couldn't accept the quote",
        description: extractErrorMessage(err, 'Please try again.'),
        variant: 'destructive',
      });
    } finally {
      setIsApprovingQuote(false);
    }
  };

  const handleRejectQuote = async () => {
    if (!order || !rejectCode) return;
    try {
      setIsRejectingQuote(true);
      const BACKEND = import.meta.env.VITE_BACKEND_URL || '';
      const res = await fetch(`${BACKEND}/api/customers/orders/${order.id}/reject-quote`, {
        method: 'POST',
        headers: {
          ...getAuthHeaders(),
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          reasonCode: rejectCode,
          reason: rejectText.trim() || undefined,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (res.status === 409) {
          await refreshOrder();
        }
        throw new Error(data.detail || `HTTP ${res.status}`);
      }
      toast({
        title: 'Quote declined',
        description: 'Our engineering team has been notified.',
      });
      setRejectDialogOpen(false);
      setRejectCode('');
      setRejectText('');
      await refreshOrder();
    } catch (err: any) {
      toast({
        title: 'Could not decline quote',
        description: extractErrorMessage(err, 'Please try again.'),
        variant: 'destructive',
      });
    } finally {
      setIsRejectingQuote(false);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center py-16 text-muted-foreground">
        <Loader2 className="h-6 w-6 animate-spin mr-2" />
        Loading order...
      </div>
    );
  }

  if (error || !order) {
    return (
      <div className="max-w-2xl mx-auto text-center py-16">
        <div className="mx-auto h-20 w-20 rounded-2xl bg-muted flex items-center justify-center mb-6">
          <Package className="h-10 w-10 text-muted-foreground" />
        </div>
        <h1 className="text-2xl font-bold text-foreground">Order Not Found</h1>
        <p className="text-muted-foreground mt-2">
          {error || "This order doesn't exist or has been removed"}
        </p>
        <button onClick={() => navigate('/')} className="btn-primary mt-6">
          Start a new order
        </button>
      </div>
    );
  }

  const isPaymentPending = order.status === 'pending_payment' || order.status === 'quote_approved';
  const isTerminalException = order.status === 'cancelled' || order.status === 'refunded';
  const hasSentQuoteLines =
    Array.isArray(order.quoteLineItems) &&
    order.quoteLineItems.some(
      (q: { sentAt?: string | null; status?: string }) =>
        Boolean(q?.sentAt) && ['sent', 'viewed', 'accepted'].includes(q?.status || '')
    );
  const isQuoteBacked = Boolean(
    order.quoteBacked ||
    order.canDeclineQuote ||
    hasSentQuoteLines ||
    order.reviewStage === 'quote_sent' ||
    order.reviewStage === 'quote_rejected'
  );
  const canDeclineQuote =
    typeof order.canDeclineQuote === 'boolean'
      ? order.canDeclineQuote
      : Boolean(
          isQuoteBacked &&
          !order.hasSucceededPayment &&
          order.reviewStage !== 'quote_rejected' &&
          ['placed', 'quote_approved', 'pending_payment'].includes(order.status) &&
          (order.reviewStage === 'quote_sent' ||
            hasSentQuoteLines ||
            (Boolean(order.reviewBeforePayment) && order.status !== 'placed'))
        );
  const isInvoiceEligible = Boolean(
    order &&
      [
        'placed',
        'quote_approved',
        'paid',
        'confirmed',
        'in_production',
        'quality_check',
        'ready',
        'shipped',
        'delivered',
      ].includes(order.status),
  );
  // Same mapping as the staff tracker (InternalOrderDetail): accepted but
  // unpaid is still "Order Placed" (it showed "Confirmed", then paying moved
  // the tracker back to "Order Placed"); paid is "Confirmed".
  const effectiveStatus =
    order.status === 'paid' ? 'confirmed'
      : order.status === 'quote_approved' || order.status === 'pending_payment' ? 'placed'
      : order.status;
  const currentStepIndex = statusSteps.findIndex((s) => s.key === effectiveStatus);

  const copyOrderNumber = () => {
    navigator.clipboard.writeText(order.orderNumber);
  };

  // Pre-checkout: the customer confirmed the model(s) but hasn't checked
  // out or paid. Not a placed order, so no success header or timeline.
  if (order.status === 'model_confirmed') {
    const itemCount = order.items?.length || 0;
    return (
      <div className="max-w-2xl mx-auto py-12">
        <div className="rounded-md border border-border bg-card p-8 text-center">
          <div className="mx-auto mb-5 flex h-14 w-14 items-center justify-center rounded-md border border-border bg-muted">
            <ShoppingCart className="h-7 w-7 text-muted-foreground" />
          </div>
          <h1 className="text-2xl font-bold text-foreground">Awaiting checkout</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            You confirmed {itemCount === 1 ? 'this model' : 'these models'}, but the order isn't placed yet.
            Complete checkout to send it to production.
          </p>
          <div className="mt-6 inline-flex items-center gap-3 rounded-md border border-border px-4 py-2">
            <span className="font-mono text-sm font-semibold text-foreground">{order.orderNumber}</span>
            <span className="text-sm text-muted-foreground">
              {itemCount} {itemCount === 1 ? 'item' : 'items'}
            </span>
            <span className="font-mono text-sm font-semibold text-foreground">
              {formatINR((order.totalAmount || 0), false)}
            </span>
          </div>
          {order.projectName && (
            <p className="mt-3 text-sm font-semibold text-primary">Project: {order.projectName}</p>
          )}
          <div className="mt-8 flex flex-col sm:flex-row items-center justify-center gap-3">
            <button
              id="order-continue-to-checkout"
              onClick={() => navigate(`/checkout?orderId=${order.id}`)}
              className="btn-primary inline-flex items-center gap-2"
            >
              Continue to checkout
              <ArrowRight className="h-4 w-4" />
            </button>
            <Link to="/orders" className="btn-secondary">
              Back to my orders
            </Link>
            {/* Drop it instead of leaving it here (#574). */}
            <DiscardDraftButton
              orderId={order.id}
              orderNumber={order.orderNumber}
              onDiscarded={() => navigate('/orders')}
              className="py-2"
            />
          </div>
        </div>
      </div>
    );
  }

  const statusCopy = getOrderStatusCopy(order, { onlinePayments });
  const HeaderIcon = STATUS_ICONS[statusCopy.icon];
  const tone = TONE_CLASSES[statusCopy.tone];

  return (
    <div className="max-w-4xl mx-auto space-y-8">
      {/* Order Status Header */}
      <div className="text-center animate-fade-in">
        <div className={cn('inline-flex h-20 w-20 items-center justify-center rounded-full mb-6', tone.circle)}>
          <HeaderIcon className={cn('h-10 w-10', tone.icon)} />
        </div>
        <h1 className="text-3xl font-bold text-foreground">
          <span data-testid="order-status-title">{statusCopy.title}</span>
        </h1>
        <p className="mt-2 text-muted-foreground">
          {statusCopy.subtitle}
        </p>

        {/* Order number */}
        <div className="mt-6 flex flex-col items-center gap-2">
          <div className="inline-flex items-center gap-3 px-6 py-3 rounded-xl bg-muted">
            <span className="text-sm text-muted-foreground">Order Number:</span>
            <span className="font-mono font-bold text-lg text-foreground">
              {order.orderNumber}
            </span>
            <button
              onClick={copyOrderNumber}
              className="p-1.5 rounded hover:bg-background transition-colors"
              title="Copy order number"
            >
              <Copy className="h-4 w-4 text-muted-foreground" />
            </button>
          </div>
          {order.projectName && (
            <p className="text-sm font-semibold text-[#ff5b43] mt-1">
              Project: {order.projectName}
            </p>
          )}
          {isInvoiceEligible && (
            <button
              type="button"
              onClick={handleDownloadInvoice}
              disabled={isDownloadingInvoice}
              className="btn-secondary inline-flex items-center gap-2 text-sm mt-2"
              data-testid="download-invoice-btn"
            >
              {isDownloadingInvoice ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Download className="h-4 w-4" />
              )}
              {isDownloadingInvoice ? 'Downloading...' : 'Download Order Summary'}
            </button>
          )}
        </div>
      </div>

      {/* Status Timeline */}
      <div className="card-industrial p-6">
        <h2 className="font-semibold text-foreground mb-6">Order Status</h2>

        {/* Custom Quote Ready for Review & Acceptance */}
        {order.reviewStage === 'quote_sent' && order.status !== 'quote_approved' && order.status !== 'paid' && (
          <div className="mb-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4 rounded-xl border border-primary/30 bg-primary/10 p-5 shadow-sm">
            <div className="flex items-center gap-3.5">
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-primary/20 text-primary">
                <FileText className="h-6 w-6" />
              </div>
              <div>
                <p className="font-semibold text-base text-foreground">Custom Quote Ready for Approval</p>
                <p className="text-xs text-muted-foreground mt-0.5 leading-relaxed">
                  Our engineering team has reviewed and priced your parts. Total: <span className="font-semibold font-mono text-foreground">{formatINR((order.totalAmount || 0), false)}</span>. {onlinePayments ? 'Accept the quote to proceed directly to payment.' : 'Accept the quote to place your order. Our team will then send you payment details.'}
                </p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2.5 shrink-0">
              <button
                type="button"
                onClick={() => setRejectDialogOpen(true)}
                disabled={isApprovingQuote || isRejectingQuote}
                className="btn-secondary px-4 py-2.5 text-sm flex items-center gap-2 border border-border hover:bg-muted text-muted-foreground hover:text-foreground transition-colors"
              >
                <XCircle className="h-4 w-4 text-destructive" />
                Decline quote
              </button>
              <button
                type="button"
                onClick={handleApproveQuoteAndPay}
                disabled={isApprovingQuote || isRejectingQuote}
                className="btn-primary shrink-0 flex items-center gap-2 shadow-md px-5 py-2.5"
              >
                {isApprovingQuote ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle className="h-4 w-4" />}
                {onlinePayments ? 'Accept quote and pay' : 'Accept quote'}
              </button>
            </div>
          </div>
        )}

        {/* Quote Declined by Customer / Under Re-review */}
        {order.reviewStage === 'quote_rejected' && (
          <div className="mb-6 flex items-start gap-3.5 rounded-xl border border-destructive/30 bg-destructive/10 p-5 text-destructive dark:text-destructive">
            <XCircle className="h-5 w-5 shrink-0 mt-0.5" />
            <div className="text-xs leading-relaxed space-y-1">
              <span className="font-semibold block text-sm text-foreground">Quote declined</span>
              <p className="text-muted-foreground">
                You declined this quote
                {order.quoteRejection?.reasonLabel ? ` (${order.quoteRejection.reasonLabel})` : ''}.
                {order.quoteRejection?.reason ? ` Note: “${order.quoteRejection.reason}”` : ''}
              </p>
              <p className="text-xs text-muted-foreground/80 mt-1">
                Our engineering team has been notified and will either review and send an updated quote or close the order.
              </p>
            </div>
          </div>
        )}

        {/* Waiting for Engineering Review */}
        {order.reviewStage === 'needs_quote' && order.status === 'placed' && (
          <div className="mb-6 flex items-start gap-3.5 rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-amber-700 dark:text-amber-400">
            <Clock className="h-5 w-5 shrink-0 mt-0.5" />
            <div className="text-xs leading-relaxed">
              <span className="font-semibold block text-sm">Under Engineering Review</span>
              Our engineering team is currently reviewing your parts and preparing your quote. You will be notified with your custom quote as soon as it is ready.
            </div>
          </div>
        )}

        {isPaymentPending && isQuoteBacked && (
          <div className="mb-4 rounded-xl border border-primary/30 bg-primary/5 p-4 flex items-start gap-3">
            <FileText className="h-5 w-5 text-primary shrink-0 mt-0.5" />
            <div className="text-xs leading-relaxed">
              <p className="font-semibold text-sm text-foreground">Custom Quote Details</p>
              <p className="text-muted-foreground mt-0.5">
                Approved custom quote for {order.items?.length || 0}{' '}
                {(order.items?.length || 0) === 1 ? 'part' : 'parts'} — Total:{' '}
                <span className="font-semibold font-mono text-foreground">
                  {formatINR((order.totalAmount || 0), false)}
                </span>
                .{' '}
                {onlinePayments
                  ? 'Complete payment below to begin manufacturing, or decline the quote to return it for revision or cancellation.'
                  : 'Accept it to go ahead: our team will then send you payment details, and production starts as soon as your payment is received. You can also decline it to ask for changes or to cancel.'}
              </p>
            </div>
          </div>
        )}

        {isPaymentPending && (
          <div className="mb-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4 rounded-lg border border-warning/30 bg-warning/10 p-4">
            <div className="flex items-center gap-3 text-warning">
              <CreditCard className="h-6 w-6 shrink-0" />
              <div>
                <p className="font-semibold text-sm">{onlinePayments ? 'Complete your payment' : 'Next: payment'}</p>
                <p className="text-xs text-warning/80 mt-0.5">
                  {!onlinePayments
                    ? OFFLINE_PAYMENT_NOTE
                    : isQuoteBacked
                      ? "Payment hasn't been completed for this quote yet. Retry payment or decline the quote."
                      : "Payment hasn't been completed for this order yet."}
                </p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2.5 shrink-0">
              {canDeclineQuote && (
                <button
                  type="button"
                  onClick={() => setRejectDialogOpen(true)}
                  disabled={isRetrying || isRejectingQuote}
                  className="btn-secondary px-4 py-2 text-sm flex items-center gap-2 border border-border hover:bg-muted text-muted-foreground hover:text-foreground transition-colors"
                >
                  <XCircle className="h-4 w-4 text-destructive" />
                  Decline quote
                </button>
              )}
              {onlinePayments && <button
                onClick={handleRetryPayment}
                disabled={isRetrying || isRejectingQuote}
                className="btn-primary shrink-0 bg-warning hover:bg-warning/90 text-warning-foreground border-none"
              >
                {isRetrying ? (
                  <span className="flex items-center gap-2"><Loader2 className="h-4 w-4 animate-spin" /> Processing...</span>
                ) : (
                  'Retry payment'
                )}
              </button>}
            </div>
          </div>
        )}
        {isTerminalException && (
          <div className="mb-6 rounded-lg border border-destructive/30 bg-destructive/10 p-4 text-sm text-destructive space-y-2">
            <div className="flex items-center gap-2 font-semibold">
              <XCircle className="h-4 w-4 shrink-0" />
              This order was {order.status} — it will not proceed further.
            </div>
            {order.notes && (
              <p className="text-xs text-muted-foreground leading-relaxed pl-6">
                <span className="font-medium text-foreground">Reason / Note:</span> {order.notes}
              </p>
            )}
          </div>
        )}
        <div className={cn('flex items-center justify-between', isTerminalException && 'opacity-50')}>
          {statusSteps.map((step, index) => {
            const isCompleted = index <= currentStepIndex;
            const isCurrent = index === currentStepIndex;
            const StepIcon = step.icon;

            return (
              <div
                key={step.key}
                className="flex flex-col items-center relative flex-1"
              >
                {/* Connector line */}
                {index > 0 && (
                  <div
                    className={cn(
                      'absolute top-5 right-1/2 w-full h-0.5 -z-10',
                      index <= currentStepIndex ? 'bg-primary' : 'bg-border'
                    )}
                  />
                )}

                {/* Icon */}
                <div
                  className={cn(
                    'h-10 w-10 rounded-full flex items-center justify-center transition-all',
                    isCompleted
                      ? 'bg-primary text-primary-foreground'
                      : 'bg-muted text-muted-foreground',
                    isCurrent && 'ring-4 ring-primary/20'
                  )}
                >
                  <StepIcon className="h-5 w-5" />
                </div>

                {/* Label */}
                <span
                  className={cn(
                    'text-xs mt-2 text-center',
                    isCompleted
                      ? 'text-foreground font-medium'
                      : 'text-muted-foreground'
                  )}
                >
                  {step.label}
                </span>
              </div>
            );
          })}
        </div>

        {/* Status history */}
        {currentStepIndex >= 0 && (
          <div className="mt-6 pt-6 border-t border-border">
            <h3 className="text-sm font-medium text-foreground mb-3">
              Status History
            </h3>
            <div className="space-y-3">
              {statusSteps.slice(0, currentStepIndex + 1).map((step, idx) => {
                const isLatest = idx === currentStepIndex;
                let stepTime = order.placedAt || order.createdAt;
                if (step.key === 'confirmed') {
                  stepTime = order.updatedAt || order.placedAt;
                } else if (step.key === 'in_production') {
                  stepTime = order.sentToProductionAt || order.updatedAt || order.placedAt;
                } else if (idx > 0) {
                  stepTime = order.updatedAt || order.placedAt;
                }

                return (
                  <div key={step.key} className="flex items-center gap-3 text-sm">
                    <div
                      className={cn(
                        'h-2 w-2 rounded-full shrink-0',
                        isLatest
                          ? 'bg-primary ring-4 ring-primary/20 animate-pulse'
                          : 'bg-primary/60'
                      )}
                    />
                    <span className={cn('capitalize', isLatest ? 'text-foreground font-medium' : 'text-muted-foreground')}>
                      {step.label}
                    </span>
                    {stepTime && (
                      <span className="text-xs text-muted-foreground ml-auto">
                        {formatDateTime(stepTime)}
                      </span>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Order Items */}
        <div className="card-industrial p-5 space-y-4">
          <h2 className="font-semibold text-foreground">
            Order Items ({order.items.length})
          </h2>

          <div className="space-y-3">
            {order.items.map((item: any) => (
              <div
                key={item.id}
                className="flex items-center gap-3 p-3 rounded-lg bg-muted/30"
              >
                <div className="h-12 w-12 rounded-lg bg-muted flex items-center justify-center shrink-0">
                  <Package className="h-5 w-5 text-muted-foreground" />
                </div>
                <div className="flex-1 min-w-0">
                  <p className="font-mono text-sm font-medium truncate">
                    {item.fileName}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    Qty: {item.quantity} {item.materialName && `· ${item.materialName}`}
                  </p>
                  {(item.reviewReason || item.operatorNotes) && (
                    <div className={cn(
                      "mt-1.5 text-xs rounded-md px-2.5 py-1.5 leading-relaxed",
                      item.cannotPrint === true
                        ? "bg-destructive/10 text-destructive border border-destructive/20 font-medium"
                        : "bg-amber-500/10 text-amber-700 dark:text-amber-400 border border-amber-500/20"
                    )}>
                      {item.operatorNotes || item.reviewReason}
                    </div>
                  )}
                </div>
                <div className="text-right shrink-0">
                  {item.cannotPrint === true ? (
                    <span className="text-xs font-semibold text-destructive">Cannot be printed</span>
                  ) : Boolean(order.reviewBeforePayment) &&
                    order.status === 'placed' &&
                    order.reviewStage !== 'quote_sent' &&
                    Boolean(item.reviewReason) &&
                    !/^Customer asked:/i.test(item.reviewReason || '') ? (
                    <p className="text-xs font-semibold text-amber-700 dark:text-amber-400">Needs a quote</p>
                  ) : item.totalPrice > 0 ? (
                    <p className="font-mono font-semibold">
                      {formatINR(item.totalPrice, false)}
                    </p>
                  ) : (
                    <p className="text-xs font-semibold text-amber-700 dark:text-amber-400">Needs a quote</p>
                  )}
                  {item.folderPath && (
                    <a
                      href={withDownloadName(getCleanModelUrl(item.folderPath) || item.folderPath, item.fileName)}
                      target="_blank"
                      rel="noopener noreferrer"
                      download={item.fileName || true}
                      className="inline-flex items-center mt-1 text-[10px] uppercase font-bold text-primary hover:text-primary/80 gap-1"
                      title={item.fileName ? `Download ${item.fileName}` : 'Download 3D Model'}
                    >
                      <Download className="h-3 w-3" /> Download Model
                    </a>
                  )}
                </div>
              </div>
            ))}
          </div>

          {/* Totals */}
          <div className="pt-4 border-t border-border space-y-2 text-sm">
            {Array.isArray((order as any).adjustments) && (order as any).adjustments.length > 0 && (
              <>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Parts</span>
                  <span className="font-mono">
                    {formatINR(((order.items || []).reduce((sum: number, it: any) => sum + (it.totalPrice || 0), 0)), false)}
                  </span>
                </div>
                {(order as any).adjustments.map((adj: any, idx: number) => (
                  <div key={adj.id || idx} className="flex justify-between">
                    <span className={adj.type === 'discount' ? 'text-emerald-600 dark:text-emerald-400' : 'text-muted-foreground'}>
                      {adj.description}
                    </span>
                    <span className={`font-mono ${adj.type === 'discount' ? 'text-emerald-600 dark:text-emerald-400' : ''}`}>
                      {adj.amount < 0 ? `-${formatINR(Math.abs(adj.amount), false)}` : formatINR(adj.amount || 0, false)}
                    </span>
                  </div>
                ))}
              </>
            )}
            <div className="flex justify-between">
              <span className="text-muted-foreground">Subtotal</span>
              <span className="font-mono">{formatINR((order.subtotal || 0), false)}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">Delivery</span>
              <span className="font-mono" data-testid="order-shipping-cost">
                {Boolean(order.reviewBeforePayment) &&
                order.status === 'placed' &&
                order.reviewStage !== 'quote_sent' &&
                order.deliveryMethod !== 'pickup' &&
                !(order.deliveryCost > 0)
                  ? 'To be quoted'
                  : formatINR((order.deliveryCost || 0), false)}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">GST</span>
              <span className="font-mono">{formatINR((order.taxAmount || 0), false)}</span>
            </div>
            <div className="flex justify-between pt-2 border-t border-border">
              <span className="font-semibold">Total</span>
              <span className="font-mono font-bold text-lg" data-testid="order-total-amount">
                {formatINR((order.totalAmount || 0), false)}
              </span>
            </div>
            {(() => {
              const unpricedReviewCount = (order.items || []).filter(
                (i) => i.cannotPrint !== true && !(i.totalPrice > 0)
              ).length;
              if (unpricedReviewCount === 0) return null;
              return (
                <p className="text-xs text-muted-foreground" data-testid="total-excludes-unpriced-note">
                  Excludes {unpricedReviewCount} {unpricedReviewCount === 1 ? 'part' : 'parts'} awaiting our quote.
                </p>
              );
            })()}
          </div>
        </div>

        {/* Shipping & Customer Info */}
        <div className="space-y-4">
          {/* Shipping */}
          <div className="card-industrial p-5 space-y-4">
            <h2 className="font-semibold text-foreground">Delivery Details</h2>

            {(order.customer || (order as any).billingName || (order as any).deliveryLine1) && (
              <div className="space-y-3">
                <div className="flex items-start gap-3">
                  <MapPin className="h-4 w-4 text-muted-foreground mt-0.5" />
                  <div className="text-sm">
                    <p className="font-medium text-foreground">
                      {(order as any).billingName || order.customer?.name}
                    </p>
                    {((order as any).billingCompany || order.customer?.company) && (
                      <p className="text-muted-foreground">{(order as any).billingCompany || order.customer?.company}</p>
                    )}
                    {/* Orders store standard/express/pickup; 'courier' is only the checkout
                        form's word for delivery, so the address never showed. */}
                    {order.deliveryMethod !== 'pickup' && ((order as any).deliveryLine1 || order.customer?.address) && (
                      <>
                        <p className="text-muted-foreground">
                          {(order as any).deliveryLine1 || order.customer?.address}
                        </p>
                        <p className="text-muted-foreground">
                          {[
                            (order as any).deliveryCity || order.customer?.city,
                            (order as any).deliveryState || order.customer?.state,
                            (order as any).deliveryPincode || order.customer?.pincode,
                          ].filter(Boolean).join(', ')}
                        </p>
                      </>
                    )}
                    {order.deliveryMethod === 'pickup' && (
                      <p className="text-muted-foreground">Pickup from our workshop</p>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-3">
                  <Truck className="h-4 w-4 text-muted-foreground" />
                  <div className="text-sm">
                    <p className="font-medium text-foreground capitalize">
                      {order.deliveryMethod === 'pickup'
                        ? 'Pickup from our workshop'
                        : 'Courier Delivery'}
                    </p>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Contact */}
          <div className="card-industrial p-5 space-y-4">
            <h2 className="font-semibold text-foreground">Contact Information</h2>

            {order.customer && (
              <div className="space-y-3">
                <div className="flex items-center gap-3">
                  <Mail className="h-4 w-4 text-muted-foreground" />
                  <span className="text-sm text-foreground">
                    {order.customer.email}
                  </span>
                </div>
                {order.customer.phone && (
                  <div className="flex items-center gap-3">
                    <Phone className="h-4 w-4 text-muted-foreground" />
                    <span className="text-sm text-foreground">
                      {order.customer.phone}
                    </span>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Next Steps */}
      <div className="card-industrial p-6 text-center" data-testid="whats-next-card">
        <h3 className="font-semibold text-foreground mb-2">What's Next?</h3>
        <p className="text-sm text-muted-foreground mb-4" data-testid="whats-next-message">
          {statusCopy.nextStep}
        </p>
        <div className="flex justify-center gap-4">
          {statusCopy.action && (
            <Link to={statusCopy.action.to} className="btn-primary" data-testid="whats-next-action">
              {statusCopy.action.label}
            </Link>
          )}
          <Link to="/" className={statusCopy.action ? 'btn-secondary group' : 'btn-primary group'}>
            Start a new order
            <ArrowRight className="h-4 w-4 group-hover:translate-x-1 transition-transform" />
          </Link>
        </div>
      </div>

      {/* Decline Quote Modal */}
      <Dialog open={rejectDialogOpen} onOpenChange={setRejectDialogOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Decline this quote?</DialogTitle>
            <DialogDescription>
              Tell us why, so our engineering team can revise the quote or cancel the order. Nothing has been charged.
            </DialogDescription>
          </DialogHeader>
          <div className="py-2 space-y-4">
            <RadioGroup value={rejectCode} onValueChange={setRejectCode} aria-label="Reason">
              {REJECTION_REASONS.map((r) => (
                <div key={r.code} className="flex items-center gap-2">
                  <RadioGroupItem id={`order-reject-${r.code}`} value={r.code} />
                  <Label htmlFor={`order-reject-${r.code}`} className="text-sm cursor-pointer">{r.label}</Label>
                </div>
              ))}
            </RadioGroup>
            <Textarea
              value={rejectText}
              onChange={(e) => setRejectText(e.target.value)}
              maxLength={1000}
              placeholder={rejectCode === 'other' ? 'Tell us briefly why (required)' : 'Anything else we should know? (optional)'}
              aria-label="Details"
              className="resize-none h-24 text-sm"
            />
          </div>
          <DialogFooter className="gap-2 sm:gap-0">
            <button
              type="button"
              className="btn-secondary px-4 py-2 text-sm"
              onClick={() => setRejectDialogOpen(false)}
              disabled={isRejectingQuote}
            >
              Keep Quote
            </button>
            <button
              type="button"
              className="btn-primary bg-destructive hover:bg-destructive/90 text-destructive-foreground px-4 py-2 text-sm flex items-center gap-2"
              disabled={isRejectingQuote || !rejectCode || (rejectCode === 'other' && !rejectText.trim())}
              onClick={handleRejectQuote}
            >
              {isRejectingQuote && <Loader2 className="h-4 w-4 animate-spin" />}
              Decline quote
            </button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
