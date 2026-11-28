import { useState } from 'react';
import { useParams, Link, useNavigate } from 'react-router-dom';
import {
  Package, ArrowLeft, User, Building2, Mail, Phone,
  Truck, CreditCard, Clock,
  Loader2, AlertCircle, MapPin, Eye, Factory, Download,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { getAuthHeaders, downloadOrderInvoice, extractErrorMessage } from '@/lib/api';
import { toast } from '@/hooks/use-toast';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { ReviewStageBadge } from '@/components/internal/ReviewStageBadge';
import { RecordPaymentDialog } from '@/components/internal/RecordPaymentDialog';
import { ModelThumbnail } from '@/components/parts/ModelThumbnail';
import { ModelViewer } from '@/components/quote/ModelViewer';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { getCleanModelUrl } from '@/lib/blobRegistry';
import { formatINR } from '@/lib/money';
import { useOrderDetailQuery, useInvalidateInternalData } from '@/hooks/useInternalData';
import type { OrderItem } from '@/types/internal';
const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

// Saved review reasons can carry a raw error page (the slicer's 403 HTML on
// 12-13 Oct 2026): show its words, not its markup.
function plainText(text: string): string {
  const plain = text.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
  return plain.length > 300 ? `${plain.slice(0, 300)}…` : plain;
}

function resolveItemModelUrl(item: OrderItem): string | undefined {
  const urlCandidate = item.folderPath || item.jobItem?.file?.url;
  if (urlCandidate) {
    return getCleanModelUrl(urlCandidate) || urlCandidate;
  }
  return undefined;
}

/** The customer's orientation, or undefined when the part is in its as-uploaded pose (#369). */
export function itemRotationDeg(item: OrderItem): [number, number, number] | undefined {
  const r: [number, number, number] = [
    Number(item.rotationXDeg) || 0,
    Number(item.rotationYDeg) || 0,
    Number(item.rotationZDeg) || 0,
  ];
  return r.some((v) => v !== 0) ? r : undefined;
}

interface Order {
  id: string;
  orderNumber: string;
  status: string;
  /** Submitted for review and not yet accepted: needs_quote / quote_sent / quote_rejected (review_stage.py). */
  reviewStage?: string | null;
  reviewBeforePayment?: boolean;
  /** Why it can't go to production yet (services/production_gate.py), or null. */
  productionBlockedReason?: string | null;
  /** The last payment staff recorded by hand. */
  paymentRecord?: { method: string; reference: string; amount: number; by: string | null; at: string | null } | null;
  deliveryMethod: string;
  deliveryCost: number;
  estimatedDays: number;
  paymentMethod: string;
  subtotal: number;
  taxAmount: number;
  totalAmount: number;
  trackingNumber?: string;
  sentToProductionAt?: string | null;
  reviewedByStaff?: boolean;
  /** Statuses staff may move this order to next (workflow_service.py, #377). */
  allowedNextStatuses?: string[];
  /** The latest quote rejection on this order (#376). */
  quoteRejection?: { reasonLabel: string | null; reason: string | null; by: string | null; at: string | null } | null;
  placedAt: string;
  updatedAt: string;
  customer: {
    id: string;
    name: string;
    email: string;
    phone?: string;
    company?: string;
    address?: string;
    city?: string;
    state?: string;
    pincode?: string;
  } | null;
  billingName?: string | null;
  billingCompany?: string | null;
  contactEmail?: string | null;
  contactPhone?: string | null;
  deliveryLine1?: string | null;
  deliveryLine2?: string | null;
  deliveryCity?: string | null;
  deliveryState?: string | null;
  deliveryPincode?: string | null;
  deliveryCountry?: string | null;
  items: OrderItem[];
  // Present on the raw API response (customer.py's get_order includes it
  // to derive reviewedByStaff) but wasn't previously in this type at all —
  // needed to warn before building a second STAFF quote against an order.
  // Every order has at least one QuoteLineItem already, auto-created by
  // the customer's own checkout pricing (see e2e verification 2026-08-19:
  // a freshly-placed order already had 1 quoteLineItem, status
  // "accepted", with no statusActorId) — that one doesn't count as "staff
  // already quoted this," only a real statusActorId does. Filter on that,
  // don't just count the array length.
  quoteLineItems?: { id: string; status: string; statusActorId?: string | null }[];
}

const statusLabels: Record<string, string> = {
  pending_payment: 'Pending Payment',
  paid: 'Paid',
  model_confirmed: 'Awaiting checkout',
  placed: 'Placed',
  quote_approved: 'Quote Approved',
  confirmed: 'Confirmed',
  in_production: 'In Production',
  quality_check: 'Quality Check',
  ready: 'Ready',
  shipped: 'Shipped',
  delivered: 'Delivered',
  cancelled: 'Cancelled',
  refunded: 'Refunded',
};

// The linear fulfillment sequence, for the progress tracker below only.
const ORDER_STATUSES = ['placed', 'confirmed', 'in_production', 'quality_check', 'ready', 'shipped', 'delivered'];
// pending_payment/paid/cancelled/refunded are real OrderStatus enum values
// (schema.prisma) but aren't points along the same fulfillment line -- they
// were previously missing from this dropdown entirely, so staff had no way
// to see OR manually set an order stuck in one of these states (e.g. after
// a failed Razorpay webhook) through this UI at all. Found live 2026-08-19.
// model_confirmed/quote_approved (#321) are customer actions, not
// fulfilment stages, so they're dropdown-only too.
const DROPDOWN_STATUSES = ['model_confirmed', 'pending_payment', 'quote_approved', ...ORDER_STATUSES, 'cancelled', 'refunded'];

export default function InternalOrderDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();

  const { data, isLoading: loading, error: queryError } = useOrderDetailQuery(id);
  const order = (data || null) as Order | null;
  const error = queryError ? (queryError as Error).message || 'Failed to load order' : null;
  const [updating, setUpdating] = useState(false);
  const [sending, setSending]   = useState(false);
  const [isApproveOpen, setIsApproveOpen] = useState(false);
  const [isShipOpen, setIsShipOpen] = useState(false);
  const [trackingDraft, setTrackingDraft] = useState('');
  const [viewingModel, setViewingModel] = useState<{ url: string; name: string; rotationDeg?: [number, number, number] } | null>(null);
  const { invalidateOrder, invalidateOrders } = useInvalidateInternalData();

  const refetchOrder = () => {
    if (!id) return;
    invalidateOrder(id);
    invalidateOrders();
  };

  const [isDownloadingInvoice, setIsDownloadingInvoice] = useState(false);
  const handleDownloadInvoice = async () => {
    if (!order || isDownloadingInvoice) return;
    try {
      setIsDownloadingInvoice(true);
      await downloadOrderInvoice(order.id, order.orderNumber);
    } catch (err: any) {
      toast({
        title: 'Download failed',
        description: extractErrorMessage(err, 'Failed to download order summary. Please try again.'),
        variant: 'destructive',
      });
    } finally {
      setIsDownloadingInvoice(false);
    }
  };

  const [isRecordPaymentOpen, setIsRecordPaymentOpen] = useState(false);
  const handleRecordPayment = async (payment: { method: string; reference: string; amount: number }) => {
    const res = await fetch(`${BACKEND}/api/customers/orders/${id}/payments/manual`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payment),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`);
    setIsRecordPaymentOpen(false);
    refetchOrder();
  };

  const handleStatusUpdate = async (newStatus: string, trackingNumber?: string) => {
    if (!id) return;
    // A delivery order is shipped with its courier tracking number (the
    // server refuses "shipped" without one): ask for it first.
    if (newStatus === 'shipped' && trackingNumber === undefined
        && order?.deliveryMethod !== 'pickup' && !order?.trackingNumber?.trim()) {
      setTrackingDraft('');
      setIsShipOpen(true);
      return;
    }
    try {
      setUpdating(true);
      const res = await fetch(`${BACKEND}/api/customers/orders/${id}/status`, {
        method: 'PATCH',
        headers: getAuthHeaders(),
        body: JSON.stringify(trackingNumber ? { status: newStatus, trackingNumber } : { status: newStatus }),
      });
      if (!res.ok) {
        const data = await res.json();
        throw new Error(data.detail || `HTTP ${res.status}`);
      }
      refetchOrder();
    } catch (err: any) {
      alert(`Failed to update status: ${err.message}`);
    } finally {
      setUpdating(false);
    }
  };

  const handleSendToProduction = async () => {
    if (!id || order?.sentToProductionAt) return;
    if (!order?.reviewedByStaff) {
      // Soft gate, not a hard block — staff can still choose to send an
      // unreviewed order (e.g. a simple, trusted repeat customer), but the
      // default path should be "reanalyze/requote first", not "click
      // straight to production." reviewedByStaff is true only once someone
      // has actually acted on this order's quote via the internal Quote
      // Builder (Approve & Create Quote below), not just because the order
      // exists.
      if (!window.confirm(
        "This order hasn't been reviewed by the internal team yet — nobody has reanalyzed the model or sent a requoted price. " +
        'Use "Approve & Create Quote" first if you want to check the slice or apply a discount.\n\n' +
        'Send to production anyway?'
      )) return;
    }
    try {
      setSending(true);
      const res = await fetch(`${BACKEND}/api/customers/orders/${id}/send-to-production`, {
        method: 'POST',
        headers: getAuthHeaders(),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      // The portal is the handoff: the order is now under Orders → In
      // Production. An email copy goes out only when one is configured.
      refetchOrder();
    } catch (err: any) {
      alert(`Failed to send to production: ${err.message}`);
    } finally {
      setSending(false);
    }
  };

  const handleApprove = () => {
    // POST /api/quotes/ is a plain, unconditional create with no
    // idempotency check — nothing stops staff from building a second full
    // quote against an order that's already been quoted, which is exactly
    // how "All Quotes" ended up with several rows for the same file/order.
    // A hard block would be wrong (a genuine re-quote after a price
    // discussion is a real workflow), so warn instead — same soft-gate
    // pattern already used below for Send to Production. Found live
    // 2026-08-19. Counts only STAFF-created quotes (statusActorId set) —
    // every order already has one auto-created by the customer's own
    // checkout pricing with no statusActorId, which doesn't count as
    // "already quoted" or this would warn on literally every order,
    // including ones no staff member has ever touched. Caught in a
    // direct e2e verification the same day: a freshly-placed order
    // already had 1 quoteLineItem before any staff action.
    // A styled confirmation with the order's summary, not a native
    // window.confirm (#370). The duplicate-quote warning is in the dialog.
    setIsApproveOpen(true);
  };
  const existingStaffQuotes = order?.quoteLineItems?.filter((q) => q.statusActorId).length || 0;
  // Same rule as each item's "Needs a quote" label below.
  const unpricedItems = (order?.items ?? []).filter((item) => !item.quoteLine && !(item.totalPrice > 0));

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64 gap-3 text-muted-foreground">
        <Loader2 className="h-6 w-6 animate-spin" />
        Loading order…
      </div>
    );
  }

  if (error || !order) {
    return (
      <div className="max-w-2xl mx-auto text-center py-16">
        <div className="mx-auto h-20 w-20 rounded-2xl bg-muted flex items-center justify-center mb-6">
          <AlertCircle className="h-10 w-10 text-muted-foreground" />
        </div>
        <h1 className="text-2xl font-bold text-foreground">Order Not Found</h1>
        <p className="text-muted-foreground mt-2">{error || 'This order doesn\'t exist'}</p>
        <button onClick={() => navigate('/dashboard/orders')} className="btn-primary mt-6">
          Back to Orders
        </button>
      </div>
    );
  }

  // -1 for pending_payment/paid/cancelled/refunded, which aren't in
  // ORDER_STATUSES (the tracker below is fulfillment-only) — clamped so the
  // progress line renders at 0% instead of a negative width.
  // A customer-approved quote sits at the same point as a staff confirmation.
  // Approved but unpaid is not "Confirmed" yet: it was shown as step 2 and
  // read as cleared for production. Paid is.
  const trackerStatus = order.status === 'paid' ? 'confirmed'
    : order.status === 'quote_approved' || order.status === 'pending_payment' ? 'placed'
    : order.status;
  // Money that arrived outside the gateway is recorded, not ticked as "Paid".
  const canRecordPayment = !!order.productionBlockedReason
    && ['quote_approved', 'pending_payment'].includes(order.status);
  const currentStatusIndex = Math.max(0, ORDER_STATUSES.indexOf(trackerStatus));
  const isPaymentPending = order.status === 'pending_payment';
  const isTerminalException = order.status === 'cancelled' || order.status === 'refunded';
  // The server refuses these (customer.py _NOT_SENDABLE); a sent order shows
  // as sent instead, whatever its status.
  const pastHandoff = !order.sentToProductionAt
    && ['in_production', 'quality_check', 'ready', 'shipped', 'delivered', 'cancelled', 'refunded'].includes(order.status);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between animate-fade-in">
        <div>
          <Link
            to="/dashboard/orders"
            className="text-sm text-muted-foreground hover:text-foreground flex items-center gap-1 mb-2"
          >
            <ArrowLeft className="h-3 w-3" />
            Back to Orders
          </Link>
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <Package className="h-5 w-5 text-primary" />
            </div>
            <div>
              <div className="flex items-center gap-3">
                <h1 className="text-2xl font-bold text-foreground font-mono">
                  {order.orderNumber}
                </h1>
                {/* In the quote loop, where it is matters more than a bare "Placed" (#433). */}
                {order.reviewStage ? (
                  <ReviewStageBadge stage={order.reviewStage} />
                ) : (
                  <StatusBadge domain="order" status={order.status} />
                )}
              </div>
              <p className="text-sm text-muted-foreground">
                Placed {new Date(order.placedAt).toLocaleString()}
              </p>
            </div>
          </div>
        </div>

        {/* Status update dropdown */}
        {/* "Send to Factory" removed — it only ever did the same thing the
            status dropdown below already does (set status=in_production),
            just as a redundant shortcut with a confusingly similar name to
            the real "Send to Production" handoff. One action, one button. */}
        <div className="flex items-center gap-3">
          {order &&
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
            ].includes(order.status) && (
            <button
              type="button"
              onClick={handleDownloadInvoice}
              disabled={isDownloadingInvoice}
              className="btn-secondary flex items-center gap-2 text-sm"
              data-testid="download-invoice-btn"
              title="Download Order Summary PDF"
            >
              {isDownloadingInvoice ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Download className="h-4 w-4" />
              )}
              {isDownloadingInvoice ? 'Downloading...' : 'Download Order Summary'}
            </button>
          )}
          {/* Nothing goes to production before the customer has accepted
              the quote and paid (#433): offered here, it skipped both. */}
          {pastHandoff ? null : !order.sentToProductionAt && order.reviewStage ? (
            <p data-testid="quote-loop-note" className="max-w-xs text-right text-xs text-muted-foreground">
              {order.reviewStage === 'quote_sent'
                ? 'Quote sent. Waiting for the customer to accept it.'
                : 'Waiting for our quote.'}{' '}
              Send to Production opens once the customer accepts and pays.
            </p>
          ) : !order.sentToProductionAt && order.productionBlockedReason ? (
            // The server's own rule (production_gate.py): it used to offer the
            // button here, then refuse it with a browser alert.
            <div className="flex items-center gap-3">
              <p data-testid="awaiting-payment-note" className="max-w-xs text-right text-xs text-muted-foreground">
                Waiting for payment of {formatINR(order.totalAmount, false)}. Send to Production opens once it's confirmed.
              </p>
              {canRecordPayment && (
                <button onClick={() => setIsRecordPaymentOpen(true)} className="btn-secondary text-sm">
                  Record payment
                </button>
              )}
            </div>
          ) : (
          <button
            onClick={handleSendToProduction}
            disabled={sending || !!order.sentToProductionAt}
            title={order.sentToProductionAt
              ? `Sent ${new Date(order.sentToProductionAt).toLocaleString()}`
              : 'Move this order to In Production, where the factory picks it up'}
            className={cn(
              'btn-primary flex items-center gap-2',
              order.sentToProductionAt && '!bg-emerald-600 hover:!bg-emerald-700 disabled:!opacity-100 cursor-default'
            )}
          >
            {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Factory className="h-4 w-4" />}
            {order.sentToProductionAt ? 'Sent to Production ✓' : 'Send to Production'}
          </button>
          )}
          <select
            value={order.status}
            onChange={(e) => handleStatusUpdate(e.target.value)}
            disabled={updating}
            className="input-field text-sm"
          >
            {/* Only the moves the server allows from here (#377); older
                responses without the list fall back to every status. */}
            {(order.allowedNextStatuses
              ? [order.status, ...order.allowedNextStatuses]
              : DROPDOWN_STATUSES
            ).map((s) => (
              <option key={s} value={s}>
                {statusLabels[s] || s}
              </option>
            ))}
          </select>
          {updating && <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />}
        </div>
      </div>

      {order.quoteRejection && (
        <div className="card-industrial border-destructive/30 bg-destructive/5 p-4 text-sm" data-testid="quote-rejection">
          <p className="font-semibold text-destructive">
            Quote rejected by {order.quoteRejection.by === 'staff' ? 'staff' : 'the customer'}: {order.quoteRejection.reasonLabel}
          </p>
          {order.quoteRejection.reason && <p className="mt-1 text-foreground">“{order.quoteRejection.reason}”</p>}
          <p className="mt-1 text-xs text-muted-foreground">
            {order.quoteRejection.at ? `${new Date(order.quoteRejection.at).toLocaleString()} · ` : ''}
            Revise and send a new quote with Approve &amp; Create Quote, or cancel the order.
          </p>
        </div>
      )}

      <RecordPaymentDialog
        open={isRecordPaymentOpen}
        orderNumber={order.orderNumber}
        total={order.totalAmount}
        onSubmit={handleRecordPayment}
        onClose={() => setIsRecordPaymentOpen(false)}
      />

      {/* Progress steps */}
      <div className="card-industrial p-5">
        {isPaymentPending && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-warning/30 bg-warning/10 p-3 text-sm text-warning">
            <AlertCircle className="h-4 w-4 shrink-0" />
            Waiting for the customer's payment. Nothing goes to production until it's confirmed.
          </div>
        )}
        {isTerminalException && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="h-4 w-4 shrink-0" />
            This order was {order.status} — it will not proceed further.
          </div>
        )}
        <div className={cn('flex items-center justify-between relative', isTerminalException && 'opacity-50')}>
          {/* Progress line */}
          <div className="absolute top-4 left-0 right-0 h-0.5 bg-border z-0" />
          <div
            className="absolute top-4 left-0 h-0.5 bg-primary z-0 transition-all duration-500"
            style={{ width: `${(currentStatusIndex / (ORDER_STATUSES.length - 1)) * 100}%` }}
          />
          {ORDER_STATUSES.map((s, i) => {
            const isDone    = i <= currentStatusIndex;
            const isCurrent = i === currentStatusIndex;
            return (
              <div key={s} className="flex flex-col items-center gap-2 z-10">
                <div className={cn(
                  'h-8 w-8 rounded-full flex items-center justify-center border-2 transition-all',
                  isDone
                    ? 'bg-primary border-primary text-primary-foreground'
                    : 'bg-background border-border text-muted-foreground',
                  isCurrent && 'ring-4 ring-primary/20'
                )}>
                  <span className="text-xs font-mono">{i + 1}</span>
                </div>
                <span className={cn(
                  'text-[10px] font-medium text-center whitespace-nowrap',
                  isDone ? 'text-primary' : 'text-muted-foreground'
                )}>
                  {statusLabels[s] || s}
                </span>
              </div>
            );
          })}
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Main */}
        <div className="lg:col-span-2 space-y-6">

          {/* Customer Details */}
          <div className="card-industrial p-5">
            <h2 className="font-semibold text-foreground mb-4 flex items-center gap-2">
              <User className="h-4 w-4 text-primary" />
              Customer Details
            </h2>
            {order.customer ? (
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="flex items-start gap-3">
                  <User className="h-4 w-4 text-muted-foreground mt-0.5" />
                  <div>
                    <p className="text-sm font-medium text-foreground">{order.customer.name}</p>
                    <p className="text-xs text-muted-foreground">Full Name</p>
                  </div>
                </div>
                {order.customer.company && (
                  <div className="flex items-start gap-3">
                    <Building2 className="h-4 w-4 text-muted-foreground mt-0.5" />
                    <div>
                      <p className="text-sm font-medium text-foreground">{order.customer.company}</p>
                      <p className="text-xs text-muted-foreground">Company</p>
                    </div>
                  </div>
                )}
                <div className="flex items-start gap-3">
                  <Mail className="h-4 w-4 text-muted-foreground mt-0.5" />
                  <div>
                    <p className="text-sm font-medium text-foreground">{order.customer.email}</p>
                    <p className="text-xs text-muted-foreground">Email</p>
                  </div>
                </div>
                {order.customer.phone && (
                  <div className="flex items-start gap-3">
                    <Phone className="h-4 w-4 text-muted-foreground mt-0.5" />
                    <div>
                      <p className="text-sm font-medium text-foreground">{order.customer.phone}</p>
                      <p className="text-xs text-muted-foreground">Phone</p>
                    </div>
                  </div>
                )}
                {(order.customer.address || order.customer.city) && (
                  <div className="flex items-start gap-3 sm:col-span-2">
                    <MapPin className="h-4 w-4 text-muted-foreground mt-0.5" />
                    <div>
                      <p className="text-sm font-medium text-foreground">
                        {[
                          order.customer.address,
                          order.customer.city,
                          order.customer.state,
                          order.customer.pincode,
                        ].filter(Boolean).join(', ')}
                      </p>
                      <p className="text-xs text-muted-foreground">Delivery Address</p>
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <p className="text-sm text-muted-foreground">No customer data</p>
            )}
          </div>

          {/* Items */}
          <div className="card-industrial overflow-hidden">
            <div className="p-4 border-b border-border">
              <h2 className="font-semibold text-foreground flex items-center gap-2">
                <Package className="h-4 w-4 text-primary" />
                Items ({order.items.length})
              </h2>
            </div>
            <div className="divide-y divide-border">
              {order.items.length === 0 ? (
                <div className="p-8 text-center text-muted-foreground text-sm">
                  No items found in this order.
                </div>
              ) : (
                order.items.map((item, index) => {
                  const modelUrl = resolveItemModelUrl(item);
                  // A real name, or the part's position: never a record id (old
                  // orders saved before names were snapshotted have none).
                  const fileName = item.fileName || item.jobItem?.file?.originalName || `Part ${index + 1}`;
                  const verdict = item.quoteLine?.dfmVerdict || null;
                  const needsQuote = unpricedItems.includes(item);
                  const material = item.materialName || item.jobItem?.material?.name;
                  const color    = item.color || item.jobItem?.color;
                  const process   = item.processName || item.jobItem?.processName || 'FDM';
                  const infill    = item.infillLabel || (item.jobItem?.infillOption?.percent != null ? `${item.jobItem.infillOption.percent}%` : undefined);
                  const precision = item.precisionLabel;
                  // Show the part the way the customer oriented and priced it (#369).
                  const rotationDeg = itemRotationDeg(item);

                  return (
                    <div key={item.id} className="flex items-center gap-4 p-4">
                      <div
                        onClick={() => modelUrl && setViewingModel({ url: modelUrl, name: fileName, rotationDeg })}
                        title={modelUrl ? 'Click to view 3D model' : undefined}
                        className={cn(
                          'h-12 w-12 rounded-xl bg-card border border-border overflow-hidden shrink-0 flex items-center justify-center relative group',
                          modelUrl && 'cursor-pointer hover:ring-2 hover:ring-primary/50 transition-all'
                        )}
                      >
                        {modelUrl ? (
                          <>
                            <ModelThumbnail modelUrl={modelUrl} rotationDeg={rotationDeg} className="h-full w-full object-cover" />
                            <div className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 flex items-center justify-center transition-opacity rounded-xl">
                              <Eye className="h-4 w-4 text-white drop-shadow-md" />
                            </div>
                          </>
                        ) : (
                          <Package className="h-5 w-5 text-muted-foreground" />
                        )}
                      </div>
                      <div className="flex-1 min-w-0">
                        {modelUrl ? (
                          <button
                            type="button"
                            onClick={() => setViewingModel({ url: modelUrl, name: fileName, rotationDeg })}
                            className="font-mono text-sm font-medium text-foreground hover:text-primary transition-colors truncate inline-block max-w-full text-left"
                          >
                            {fileName}
                          </button>
                        ) : (
                          <p className="font-mono text-sm font-medium text-foreground truncate">
                            {fileName}
                          </p>
                        )}
                        <p className="text-xs text-muted-foreground">
                          {[process, material, color, precision, infill ? `${infill} infill` : null]
                            .filter(Boolean).join(' • ')}
                        </p>
                        {/* What the factory needs to print it: the file and the
                            customer's orientation (the file is as uploaded). */}
                        {modelUrl && (
                          <p className="text-xs">
                            <a
                              href={modelUrl}
                              download={fileName}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="text-primary hover:underline"
                              data-testid={`download-${item.id}`}
                            >
                              Download file
                            </a>
                            {rotationDeg && (
                              <span className="text-muted-foreground" data-testid={`orientation-${item.id}`}>
                                {' · '}Print rotated X {rotationDeg[0]}°, then Y {rotationDeg[1]}°, then Z {rotationDeg[2]}°
                              </span>
                            )}
                          </p>
                        )}
                        {/* DFM result for staff review (it was not shown at all) */}
                        <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px]">
                          {verdict && (
                            <span
                              data-testid={`dfm-${item.id}`}
                              className={cn(
                                'rounded-full px-2 py-0.5 font-semibold uppercase',
                                verdict === 'pass' && 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400',
                                (verdict === 'warn' || verdict === 'surcharge') && 'bg-amber-500/10 text-amber-700 dark:text-amber-400',
                                (verdict === 'consult' || verdict === 'block') && 'bg-destructive/10 text-destructive',
                              )}
                            >
                              DFM {verdict}{item.quoteLine?.dfmScore != null ? ` · ${item.quoteLine.dfmScore}` : ''}
                            </span>
                          )}
                          {item.reviewReason && <span className="text-amber-700 dark:text-amber-400">{plainText(item.reviewReason)}</span>}
                        </div>
                        {/* What the automatic check measured, worst first */}
                        {Array.isArray(item.dfmFindings) && item.dfmFindings.length > 0 && (
                          <ul className="mt-1.5 space-y-0.5 text-[11px]" data-testid={`dfm-findings-${item.id}`}>
                            {item.dfmFindings.map((f, i) => (
                              <li key={`${f.check}-${i}`} className="flex items-start gap-1.5">
                                <span
                                  aria-hidden
                                  className={cn(
                                    'mt-1 h-1.5 w-1.5 shrink-0 rounded-full',
                                    f.severity === 'fail' && 'bg-destructive',
                                    f.severity === 'warn' && 'bg-amber-500',
                                    f.severity === 'info' && 'bg-muted-foreground/50',
                                  )}
                                />
                                <span className={f.severity === 'info' ? 'text-muted-foreground' : 'text-foreground'}>{f.text}</span>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                      <div className="text-right shrink-0">
                        {needsQuote ? (
                          <p className="text-xs font-semibold text-amber-700 dark:text-amber-400">Needs a quote</p>
                        ) : (
                          <p className="font-mono font-semibold text-foreground">
                            {formatINR((item.totalPrice || 0), false)}
                          </p>
                        )}
                        <p className="text-xs text-muted-foreground">Qty: {item.quantity}</p>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
            {/* Opened to 'model_confirmed' too (was 'placed'-only) — an order
                created via the customer's own direct "Confirm Order" click
                starts at 'model_confirmed' (was 'confirmed' before #321;
                legacy rows keep it) and may never reach 'placed' (that
                needs a full checkout with delivery/payment), which left no
                path into internal reanalysis/requoting for it at all.
                Found live 2026-08-11. */}
            {/* Not while a quote is with the customer: a second one would be a
                duplicate (#433). After a rejection, it's the revised quote. */}
            {order.reviewStage === 'quote_sent' ? (
              <div className="p-4 bg-muted/30 border-t border-border text-right text-sm text-muted-foreground" data-testid="quote-with-customer">
                The quote is with the customer. If they reject it, you can send a revised one here.
              </div>
            ) : order.items.length > 0 && (order.status === 'placed' || order.status === 'model_confirmed' || order.status === 'confirmed') && (
              <div className="p-4 bg-muted/30 border-t border-border flex justify-end">
                <button onClick={handleApprove} className="btn-primary">
                  {order.reviewStage === 'quote_rejected' ? 'Create Revised Quote' : 'Approve & Create Quote'}
                </button>
              </div>
            )}
          </div>
        </div>

        {/* Sidebar */}
        <div className="space-y-4">
          {/* Order Summary */}
          <div className="card-industrial p-5 space-y-4">
            <h2 className="font-semibold text-foreground">Order Summary</h2>
            {/* A part that couldn't be priced isn't in these sums: say so, or
                the total reads as the whole order (found 2026-10-23,
                FW-1A139B59292: 4 parts, total of 3). */}
            {unpricedItems.length > 0 && (
              <p className="text-xs text-amber-700 dark:text-amber-400" data-testid="unpriced-parts-note">
                {order.items.length - unpricedItems.length} of {order.items.length} parts priced.{' '}
                {unpricedItems.map((i) => i.fileName || 'A part').join(', ')}{' '}
                {unpricedItems.length === 1 ? 'needs' : 'need'} a price in the quote and {unpricedItems.length === 1 ? 'is' : 'are'} not in the total below.
              </p>
            )}
            <div className="space-y-3 text-sm">
              <div className="flex justify-between">
                <span className="text-muted-foreground">Subtotal</span>
                <span className="font-mono">{formatINR(order.subtotal, false)}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">GST (18%)</span>
                <span className="font-mono">{formatINR(order.taxAmount, false)}</span>
              </div>
              {order.deliveryCost > 0 && (
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Delivery</span>
                  <span className="font-mono">{formatINR(order.deliveryCost, false)}</span>
                </div>
              )}
              <div className="flex justify-between pt-3 border-t border-border">
                <span className="font-semibold text-foreground">{unpricedItems.length > 0 ? 'Total so far' : 'Total'}</span>
                <span className="font-mono font-bold text-xl text-foreground">
                  {formatINR(order.totalAmount, false)}
                </span>
              </div>
            </div>
          </div>

          {/* Delivery & Payment */}
          <div className="card-industrial p-5 space-y-4">
            <h2 className="font-semibold text-foreground">Delivery & Payment</h2>
            <div className="space-y-3">
              {order.paymentRecord && (
                <p className="text-xs text-success" data-testid="payment-record">
                  Paid by {order.paymentRecord.method.replace('_', ' ')} · ref {order.paymentRecord.reference}
                  {' '}· {formatINR(order.paymentRecord.amount, false)}
                  {order.paymentRecord.by ? ` · recorded by ${order.paymentRecord.by}` : ''}
                </p>
              )}
              <div className="flex items-center gap-3">
                <Truck className="h-4 w-4 text-muted-foreground shrink-0" />
                <div>
                  <p className="text-sm font-medium text-foreground capitalize">
                    {order.deliveryMethod?.replace('_', ' ')}
                  </p>
                  <p className="text-xs text-muted-foreground">~{order.estimatedDays} business days</p>
                </div>
              </div>
              <div className="flex items-center gap-3">
                <CreditCard className="h-4 w-4 text-muted-foreground shrink-0" />
                <div>
                  <p className="text-sm font-medium text-foreground capitalize">
                    {order.paymentMethod?.replace('_', ' ')}
                  </p>
                  <p className="text-xs text-muted-foreground">Payment method</p>
                </div>
              </div>
              {order.trackingNumber && !order.trackingNumber.includes('[CART_SNAPSHOT]') && (
                <div className="flex items-start gap-3">
                  <Package className="h-4 w-4 text-muted-foreground shrink-0 mt-0.5" />
                  <div>
                    <p className="text-sm font-medium text-foreground font-mono break-all">
                      {order.trackingNumber.length > 40
                        ? order.trackingNumber.slice(0, 40) + '…'
                        : order.trackingNumber}
                    </p>
                    <p className="text-xs text-muted-foreground">Tracking / Notes</p>
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* Customer & Contact Details */}
          <div className="card-industrial p-5 space-y-4">
            <h2 className="font-semibold text-foreground">Customer & Contact</h2>
            <div className="space-y-3 text-sm">
              <div className="flex items-start gap-3">
                <User className="h-4 w-4 text-muted-foreground shrink-0 mt-0.5" />
                <div>
                  <p className="font-medium text-foreground">
                    {order.billingName || order.customer?.name || '—'}
                  </p>
                  {(order.billingCompany || order.customer?.company) && (
                    <p className="text-xs text-muted-foreground">
                      {order.billingCompany || order.customer?.company}
                    </p>
                  )}
                </div>
              </div>
              {(order.contactEmail || order.customer?.email) && (
                <div className="flex items-center gap-3">
                  <Mail className="h-4 w-4 text-muted-foreground shrink-0" />
                  <a
                    href={`mailto:${order.contactEmail || order.customer?.email}`}
                    className="text-primary hover:underline truncate"
                  >
                    {order.contactEmail || order.customer?.email}
                  </a>
                </div>
              )}
              {(order.contactPhone || order.customer?.phone) && (
                <div className="flex items-center gap-3">
                  <Phone className="h-4 w-4 text-muted-foreground shrink-0" />
                  <a
                    href={`tel:${order.contactPhone || order.customer?.phone}`}
                    className="text-foreground hover:text-primary transition-colors"
                  >
                    {order.contactPhone || order.customer?.phone}
                  </a>
                </div>
              )}
              {(order.deliveryLine1 || order.customer?.address) && (
                <div className="flex items-start gap-3 pt-2 border-t border-border">
                  <MapPin className="h-4 w-4 text-muted-foreground shrink-0 mt-0.5" />
                  <div className="text-xs text-muted-foreground leading-relaxed">
                    <p className="text-foreground">{order.deliveryLine1 || order.customer?.address}</p>
                    {order.deliveryLine2 && <p>{order.deliveryLine2}</p>}
                    <p>
                      {[
                        order.deliveryCity || order.customer?.city,
                        order.deliveryState || order.customer?.state,
                        order.deliveryPincode || order.customer?.pincode,
                        order.deliveryCountry,
                      ].filter(Boolean).join(', ')}
                    </p>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      <AlertDialog open={isApproveOpen} onOpenChange={setIsApproveOpen}>
        <AlertDialogContent className="bg-card border-border text-foreground shadow-elevated rounded-2xl">
          <AlertDialogHeader>
            <AlertDialogTitle className="text-foreground">Approve this order and build a quote?</AlertDialogTitle>
            <AlertDialogDescription asChild>
              <div className="space-y-3 text-sm text-muted-foreground">
                <dl className="grid grid-cols-[auto,1fr] gap-x-4 gap-y-1">
                  <dt>Order</dt>
                  <dd className="font-mono text-foreground">{order.orderNumber}</dd>
                  <dt>Customer</dt>
                  <dd className="text-foreground">{order.customer?.name || '—'}{order.customer?.company ? ` · ${order.customer.company}` : ''}</dd>
                  <dt>Parts</dt>
                  <dd className="text-foreground">
                    {order.items.length}
                    {unpricedItems.length > 0 && ` (${order.items.length - unpricedItems.length} priced)`}
                  </dd>
                  {/* Unpriced parts aren't in the total yet: "Total" read as final. */}
                  <dt>{unpricedItems.length > 0 ? 'Total so far' : 'Total'}</dt>
                  <dd className="font-mono text-foreground" data-testid="approve-total">{formatINR((order.totalAmount || 0), false)}</dd>
                </dl>
                {existingStaffQuotes > 0 && (
                  <p role="alert" className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-amber-700 dark:text-amber-400">
                    This order already has {existingStaffQuotes} staff-created quote{existingStaffQuotes > 1 ? 's' : ''}.
                    Building a new one creates another quote instead of editing it. Check "All Quotes" first if you
                    only need to resend or adjust the price.
                  </p>
                )}
              </div>
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={() => navigate(`/dashboard/quote/new?orderId=${order.id}`)}>
              {existingStaffQuotes > 0 ? 'Build another quote' : 'Approve & build quote'}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={isShipOpen} onOpenChange={setIsShipOpen}>
        <AlertDialogContent className="bg-card border-border text-foreground shadow-elevated rounded-2xl">
          <AlertDialogHeader>
            <AlertDialogTitle className="text-foreground">Mark {order.orderNumber} as shipped</AlertDialogTitle>
            <AlertDialogDescription asChild>
              <div className="space-y-2 text-sm text-muted-foreground">
                <label htmlFor="tracking-number" className="block">Courier tracking number</label>
                <input
                  id="tracking-number"
                  data-testid="tracking-number"
                  value={trackingDraft}
                  onChange={(e) => setTrackingDraft(e.target.value)}
                  maxLength={100}
                  className="input-field w-full"
                  placeholder="e.g. DTDC D12345678"
                  autoFocus
                />
              </div>
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              disabled={!trackingDraft.trim()}
              onClick={() => handleStatusUpdate('shipped', trackingDraft.trim())}
            >
              Mark shipped
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {viewingModel && (
        <Dialog open={!!viewingModel}onOpenChange={(open) => !open && setViewingModel(null)}>
          <DialogContent className="max-w-4xl bg-card border-border text-foreground p-0 overflow-hidden rounded-2xl shadow-elevated">
            <div className="flex flex-col h-[650px]">
              <div className="flex items-center justify-between p-4 border-b border-border bg-muted/40 pr-12">
                <div className="flex items-center gap-2 min-w-0">
                  <Package className="h-5 w-5 text-primary shrink-0" />
                  <h3 className="font-semibold text-foreground text-sm font-mono truncate">{viewingModel.name}</h3>
                </div>
              </div>
              <div className="flex-1 relative bg-secondary/10">
                <ModelViewer
                  className="w-full h-full"
                  fileUrl={viewingModel.url}
                  rotationDeg={viewingModel.rotationDeg}
                  onClose={() => setViewingModel(null)}
                />
              </div>
            </div>
          </DialogContent>
        </Dialog>
      )}
    </div>
  );
}
