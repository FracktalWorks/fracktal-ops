import { useEffect, useRef, useState } from 'react';
import { useParams, Link, useNavigate } from 'react-router-dom';
import {
  Package, ArrowLeft, User, Building2, Mail, Phone,
  Truck, CreditCard, Clock,
  Loader2, AlertCircle, MapPin, Eye, Factory, Download,
  IndianRupee, XCircle, AlertTriangle, Send, CheckCircle, Lock, RotateCcw,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { getAuthHeaders, downloadOrderInvoice, extractErrorMessage } from '@/lib/api';
import { toast } from '@/hooks/use-toast';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { ReviewStageBadge } from '@/components/internal/ReviewStageBadge';
import { RecordPaymentDialog } from '@/components/internal/RecordPaymentDialog';
import { SendUnpaidDialog } from '@/components/internal/SendUnpaidDialog';
import { ResolveReconciliationDialog } from '@/components/internal/ResolveReconciliationDialog';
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

const CANNOT_PRINT_PRESETS = [
  {
    id: 'thin-walls',
    label: 'Thin walls (< 0.8mm)',
    text: 'Wall thickness is below the 0.8mm minimum manufacturing threshold for FDM printing; features may collapse or fail slicing.',
  },
  {
    id: 'non-manifold',
    label: 'Non-manifold mesh',
    text: 'Mesh contains non-manifold edges, inverted surface normals, or open boundaries that prevent slicing into valid toolpaths.',
  },
  {
    id: 'build-volume',
    label: 'Exceeds build volume',
    text: 'Part dimensions exceed the printable build envelope of the selected machine profile.',
  },
  {
    id: 'overhangs',
    label: 'Extreme overhangs',
    text: 'Geometry contains severe steep overhangs (> 65°) without feasible anchor points for support material.',
  },
  {
    id: 'slice-timeout',
    label: 'Mesh too complex / timeout',
    text: 'Pathological mesh complexity or micro-lattice density caused slicing timeout; model needs decimation or simplification.',
  },
];

interface PaymentReconciliationItem {
  id?: string | null;
  reason: string;
  paymentId?: string | null;
  intentId?: string | null;
  gateway?: string | null;
  gatewayPaymentId?: string | null;
  amountPaise?: number | null;
  expectedOrderTotalPaise?: number | null;
  orderStatus?: string | null;
  refundRequired?: boolean;
  instructions: string;
  createdAt?: string | null;
  /** Set once staff mark it resolved (#550); null while it still needs action. */
  resolvedAt?: string | null;
  resolvedBy?: string | null;
  resolutionNote?: string | null;
}

function reconciliationSummary(item: PaymentReconciliationItem): string {
  return [
    item.reason.replace(/_/g, ' '),
    item.gateway ? ` (${item.gateway})` : '',
    typeof item.amountPaise === 'number' ? ` — Captured ${formatINR(item.amountPaise)}` : '',
    typeof item.expectedOrderTotalPaise === 'number' ? ` vs Expected ${formatINR(item.expectedOrderTotalPaise)}` : '',
  ].join('');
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
  /** Unpaid bank transfer / Pay Later that skipped review: staff may send it anyway with a reason (#479). */
  productionOverrideAllowed?: boolean;
  /** Set when it was sent before payment: who and why (#479). */
  productionOverride?: { reason: string; by: string | null; at: string | null } | null;
  /** When a payment succeeded (gateway or recorded by hand); stays set as the status moves on. */
  paidAt?: string | null;
  /** The last payment staff recorded by hand. */
  paymentRecord?: { method: string; reference: string; amount: number; by: string | null; at: string | null } | null;
  /** Staff-only reconciliation / manual refund flags for late or mismatched captures. */
  paymentReconciliation?: PaymentReconciliationItem[];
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
  const [sending, setSending] = useState(false);
  const [isApproveOpen, setIsApproveOpen] = useState(false);
  const [isShipOpen, setIsShipOpen] = useState(false);
  const [trackingDraft, setTrackingDraft] = useState('');
  const [viewingModel, setViewingModel] = useState<{ url: string; name: string; rotationDeg?: [number, number, number] } | null>(null);
  const { invalidateOrder, invalidateOrders, invalidateQuotes } = useInvalidateInternalData();

  // Every order action refreshes All Quotes too (#538): the list's status
  // and its needs-quote / awaiting-customer filters come from the order
  // (review_stage), so a status change, Send to Production or a recorded
  // payment changes them as much as sending a quote does. Only mounted
  // queries refetch, so this costs nothing on this page.
  const refetchOrder = () => {
    if (!id) return;
    invalidateOrder(id);
    invalidateOrders();
    invalidateQuotes();
  };

  const [isDownloadingInvoice, setIsDownloadingInvoice] = useState(false);
  const [deliveryDraft, setDeliveryDraft] = useState('');
  const [savingDelivery, setSavingDelivery] = useState(false);
  useEffect(() => {
    setDeliveryDraft(order?.deliveryCost != null && order.deliveryCost > 0 ? order.deliveryCost.toFixed(2) : '');
  }, [order?.id, order?.deliveryCost]);

  const handleSaveDeliveryCost = async () => {
    if (!order) return;
    const raw = deliveryDraft.trim();
    const parsed = raw === '' ? 0 : Number(raw);
    if (!Number.isFinite(parsed) || parsed < 0) {
      toast({
        title: 'Invalid delivery charge',
        description: 'Enter a non-negative amount in rupees.',
        variant: 'destructive',
      });
      return;
    }
    setSavingDelivery(true);
    try {
      const res = await fetch(`${BACKEND}/api/customers/orders/${order.id}/delivery-cost`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
        body: JSON.stringify({ deliveryCost: parsed }),
      });
      if (!res.ok) {
        const errBody = await res.json().catch(() => null);
        throw new Error(errBody?.detail || `HTTP ${res.status}`);
      }
      toast({
        title: 'Delivery charge saved',
        description: parsed > 0 ? `Updated to ${formatINR(parsed, false)}.` : 'Delivery charge set to ₹0.00.',
      });
      refetchOrder();
    } catch (err: any) {
      toast({
        title: 'Could not save delivery charge',
        description: err?.message || 'Please try again.',
        variant: 'destructive',
      });
    } finally {
      setSavingDelivery(false);
    }
  };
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

  const [isRecordPaymentOpen, setIsRecordPaymentOpen] = useState(false);
  const [resolvingFlag, setResolvingFlag] = useState<PaymentReconciliationItem | null>(null);
  const handleResolveReconciliation = async (note: string) => {
    if (!resolvingFlag?.id) return;
    const res = await fetch(
      `${BACKEND}/api/customers/orders/${id}/payment-reconciliation/${resolvingFlag.id}/resolve`,
      { method: 'POST', headers: getAuthHeaders(), body: JSON.stringify({ note }) },
    );
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`);
    setResolvingFlag(null);
    toast({ title: 'Marked resolved', description: 'The payment issue is recorded as resolved on this order.' });
    refetchOrder();
  };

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
    if (newStatus === 'cancelled') {
      const confirmMsg = unprintableItems.length > 0
        ? `Cancel order ${order?.orderNumber}? The customer will receive an email explaining why the part(s) could not be manufactured, along with the engineer review notes and CAD fix recommendations.`
        : `Are you sure you want to cancel order ${order?.orderNumber}? This action cannot be undone.`;
      if (!window.confirm(confirmMsg)) {
        return;
      }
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

  // An unpaid bank transfer / Pay Later order, sent anyway with a reason (#479).
  // The dialog is the confirmation; the server checks the order may be overridden.
  const [isSendUnpaidOpen, setIsSendUnpaidOpen] = useState(false);
  const handleSendUnpaid = async (overrideReason: string) => {
    if (!id) return;
    const res = await fetch(`${BACKEND}/api/customers/orders/${id}/send-to-production`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify({ overrideReason }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`);
    setIsSendUnpaidOpen(false);
    refetchOrder();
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
  const isItemUnprintable = (item: OrderItem) => item.cannotPrint === true;

  const existingStaffQuotes = order?.quoteLineItems?.filter((q) => q.statusActorId).length || 0;
  const unprintableItems = (order?.items ?? []).filter(isItemUnprintable);
  const printableItems = (order?.items ?? []).filter((item) => !isItemUnprintable(item));
  // Resolved flags leave the red banner but stay listed, with who and why (#550).
  const openReconciliation = (order?.paymentReconciliation ?? []).filter((r) => !r.resolvedAt);
  const resolvedReconciliation = (order?.paymentReconciliation ?? []).filter((r) => r.resolvedAt);
  // Printable items that still need an engineering review / price quote.
  const unpricedItems = printableItems.filter((item) => !item.quoteLine && !(item.totalPrice > 0));
  const hasPrintableParts = printableItems.length > 0;
  const orderSubtotal = (order?.subtotal ?? order?.items?.reduce((sum: number, it: OrderItem) => sum + (it.totalPrice || 0), 0)) || 0;
  const orderTotal = (order?.totalAmount ?? orderSubtotal) || 0;
  const isOrderPriced = hasPrintableParts && unpricedItems.length === 0 && orderSubtotal > 0 && orderTotal > 0;

  // Per-item pricing dialog state
  const [pricingItem, setPricingItem] = useState<OrderItem | null>(null);
  const [unitPriceDraft, setUnitPriceDraft] = useState('');
  const [savingPrice, setSavingPrice] = useState(false);
  const [priceError, setPriceError] = useState<string | null>(null);

  // Per-item cannot print dialog state
  const [cannotPrintItem, setCannotPrintItem] = useState<OrderItem | null>(null);
  const [cannotPrintNoteDraft, setCannotPrintNoteDraft] = useState('');
  const [savingCannotPrint, setSavingCannotPrint] = useState(false);
  const [cannotPrintError, setCannotPrintError] = useState<string | null>(null);

  const handleOpenPricingModal = (item: OrderItem) => {
    setPricingItem(item);
    setUnitPriceDraft(item.unitPrice && item.unitPrice > 0 ? String(item.unitPrice) : '');
    setPriceError(null);
  };

  const handleOpenCannotPrintModal = (item: OrderItem) => {
    setCannotPrintItem(item);
    const existing = item.operatorNotes || (item.reviewReason?.startsWith('Cannot be printed: ') ? item.reviewReason.replace('Cannot be printed: ', '') : '');
    setCannotPrintNoteDraft(existing);
    setCannotPrintError(null);
  };

  const handleSavePrice = async () => {
    if (!id || !pricingItem) return;
    const priceVal = parseFloat(unitPriceDraft);
    if (isNaN(priceVal) || priceVal < 0) {
      setPriceError('Please enter a valid unit price (₹0 or greater).');
      return;
    }
    try {
      setSavingPrice(true);
      setPriceError(null);
      const res = await fetch(`${BACKEND}/api/customers/orders/${id}/items/${pricingItem.id}`, {
        method: 'PATCH',
        headers: {
          ...getAuthHeaders(),
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          unitPrice: priceVal,
          cannotPrint: false,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `HTTP ${res.status}`);
      }
      setPricingItem(null);
      refetchOrder();
    } catch (err: any) {
      setPriceError(err.message || 'Failed to update item price');
    } finally {
      setSavingPrice(false);
    }
  };

  const handleSaveCannotPrint = async () => {
    if (!id || !cannotPrintItem) return;
    const note = cannotPrintNoteDraft.trim();
    if (!note) {
      setCannotPrintError('Please provide a note or description explaining why the part cannot be printed.');
      return;
    }
    try {
      setSavingCannotPrint(true);
      setCannotPrintError(null);
      const res = await fetch(`${BACKEND}/api/customers/orders/${id}/items/${cannotPrintItem.id}`, {
        method: 'PATCH',
        headers: {
          ...getAuthHeaders(),
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          cannotPrint: true,
          note: note,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `HTTP ${res.status}`);
      }
      setCannotPrintItem(null);
      refetchOrder();
    } catch (err: any) {
      setCannotPrintError(err.message || 'Failed to mark item as unprintable');
    } finally {
      setSavingCannotPrint(false);
    }
  };

  const [sendingQuote, setSendingQuote] = useState(false);
  const [approvingQuote, setApprovingQuote] = useState(false);
  // Staff approving on the customer's behalf say how the customer agreed (#487).
  const [isAgreedOpen, setIsAgreedOpen] = useState(false);
  const [agreedVia, setAgreedVia] = useState('');
  const [agreedNote, setAgreedNote] = useState('');

  const handleSendQuoteToCustomer = async () => {
    if (!id) return;
    try {
      setSendingQuote(true);
      const res = await fetch(`${BACKEND}/api/customers/orders/${id}/send-quote`, {
        method: 'POST',
        headers: getAuthHeaders(),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `HTTP ${res.status}`);
      }
      refetchOrder();
    } catch (err: any) {
      alert(err.message || 'Failed to send quote');
    } finally {
      setSendingQuote(false);
    }
  };

  const handleDirectApproveQuote = async () => {
    if (!id) return;
    if (!isOrderPriced) {
      alert("Cannot approve order: The order subtotal is ₹0 or printable parts have no price. Please price the parts or cancel the order.");
      return;
    }
    setAgreedVia('');
    setAgreedNote('');
    setIsAgreedOpen(true);
  };

  const confirmDirectApproveQuote = async () => {
    if (!id || !agreedVia) return;
    try {
      setApprovingQuote(true);
      const res = await fetch(`${BACKEND}/api/customers/orders/${id}/approve-quote`, {
        method: 'POST',
        headers: { ...getAuthHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({ agreedVia, note: agreedNote.trim() || undefined }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `HTTP ${res.status}`);
      }
      setIsAgreedOpen(false);
      refetchOrder();
    } catch (err: any) {
      alert(err.message || 'Failed to approve quote');
    } finally {
      setApprovingQuote(false);
    }
  };

  const [recallingQuote, setRecallingQuote] = useState(false);

  const handleRecallQuote = async () => {
    if (!id) return;
    if (!window.confirm(`Recall the quote for order ${order?.orderNumber} to revise prices or review notes?`)) {
      return;
    }
    try {
      setRecallingQuote(true);
      const res = await fetch(`${BACKEND}/api/customers/orders/${id}/recall-quote`, {
        method: 'POST',
        headers: getAuthHeaders(),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `HTTP ${res.status}`);
      }
      refetchOrder();
    } catch (err: any) {
      alert(err.message || 'Failed to recall quote');
    } finally {
      setRecallingQuote(false);
    }
  };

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
  // Confirmed too: an unpaid order that reached it can only be unblocked
  // this way (#545); the server keeps it at Confirmed. Placed: a bank
  // transfer / Pay Later order waits there for its payment (#479). A review
  // order at Placed shows the quote loop note above instead.
  const canRecordPayment = !!order.productionBlockedReason
    && ['placed', 'quote_approved', 'pending_payment', 'confirmed'].includes(order.status);
  const currentStatusIndex = Math.max(0, ORDER_STATUSES.indexOf(trackerStatus));
  const isPaymentPending = order.status === 'pending_payment';
  const isTerminalException = order.status === 'cancelled' || order.status === 'refunded';
  // The server refuses these (customer.py _NOT_SENDABLE); a sent order shows
  // as sent instead, whatever its status.
  const pastHandoff = !order.sentToProductionAt
    && ['in_production', 'quality_check', 'ready', 'shipped', 'delivered', 'cancelled', 'refunded'].includes(order.status);
  const isPaidOrFulfilling = order.status === 'paid' || !!order.sentToProductionAt || ['confirmed', 'in_production', 'quality_check', 'ready', 'shipped', 'delivered', 'cancelled', 'refunded'].includes(order.status);
  const isQuoteDeclared = order.reviewStage === 'quote_sent' || order.status === 'quote_approved';
  const isPriceLocked = isPaidOrFulfilling || isQuoteDeclared;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4 animate-fade-in">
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
        <div className="flex flex-col items-end gap-2">
          <div className="flex flex-wrap items-center justify-end gap-2.5">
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
                  className="btn-secondary h-10 shrink-0 whitespace-nowrap px-4 text-sm"
                  data-testid="download-invoice-btn"
                  title="Download Order Summary PDF"
                >
                  {isDownloadingInvoice ? (
                    <Loader2 className="h-4 w-4 shrink-0 animate-spin" />
                  ) : (
                    <Download className="h-4 w-4 shrink-0" />
                  )}
                  {isDownloadingInvoice ? 'Downloading...' : 'Download Order Summary'}
                </button>
              )}
            {/* Nothing goes to production before the customer has accepted
                the quote and paid (#433): offered here, it skipped both. */}
            {pastHandoff ? null : !order.sentToProductionAt && order.reviewStage ? null : !order.sentToProductionAt && order.productionBlockedReason ? (
              // The server's own rule (production_gate.py): it used to offer the
              // button here, then refuse it with a browser alert.
              <>
                {canRecordPayment && (
                  <button
                    onClick={() => setIsRecordPaymentOpen(true)}
                    className="btn-secondary h-10 shrink-0 whitespace-nowrap px-4 text-sm"
                  >
                    Record payment
                  </button>
                )}
                {order.productionOverrideAllowed && (
                  <button
                    onClick={() => setIsSendUnpaidOpen(true)}
                    className="btn-secondary h-10 shrink-0 whitespace-nowrap px-4 text-sm"
                    data-testid="send-unpaid-open"
                    title="Send it before payment, with a reason that is saved on the order"
                  >
                    Send unpaid…
                  </button>
                )}
              </>
            ) : (
              <button
                onClick={handleSendToProduction}
                disabled={sending || !!order.sentToProductionAt}
                title={order.sentToProductionAt
                  ? `Sent ${new Date(order.sentToProductionAt).toLocaleString()}`
                  : 'Move this order to In Production, where the factory picks it up'}
                className={cn(
                  'btn-primary h-10 shrink-0 whitespace-nowrap px-4 text-sm',
                  order.sentToProductionAt && '!bg-emerald-600 hover:!bg-emerald-700 disabled:!opacity-100 cursor-default'
                )}
              >
                {sending ? <Loader2 className="h-4 w-4 shrink-0 animate-spin" /> : <Factory className="h-4 w-4 shrink-0" />}
                {order.sentToProductionAt ? 'Sent to Production ✓' : 'Send to Production'}
              </button>
            )}
            <select
              value={order.status}
              onChange={(e) => handleStatusUpdate(e.target.value)}
              disabled={updating}
              className="input-field h-10 w-auto min-w-[150px] shrink-0 text-sm"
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
            {updating && <Loader2 className="h-4 w-4 shrink-0 animate-spin text-muted-foreground" />}
          </div>

          {!pastHandoff && !order.sentToProductionAt && order.reviewStage ? (
            <p data-testid="quote-loop-note" className="max-w-md text-right text-xs text-muted-foreground">
              {order.reviewStage === 'quote_sent'
                ? 'Quote sent. Waiting for the customer to accept it.'
                : 'Waiting for our quote.'}{' '}
              Send to Production opens once the customer accepts and pays.
            </p>
          ) : !pastHandoff && !order.sentToProductionAt && order.productionBlockedReason ? (
            <p data-testid="awaiting-payment-note" className="max-w-md text-right text-xs text-muted-foreground">
              Waiting for payment of {formatINR(order.totalAmount, false)}.{' '}
              {order.productionOverrideAllowed
                ? 'Record it when it arrives, or send it unpaid with a reason.'
                : "Send to Production opens once it's confirmed."}
            </p>
          ) : null}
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

      <SendUnpaidDialog
        open={isSendUnpaidOpen}
        orderNumber={order.orderNumber}
        paymentMethod={order.paymentMethod}
        total={formatINR(order.totalAmount, false)}
        onSubmit={handleSendUnpaid}
        onClose={() => setIsSendUnpaidOpen(false)}
      />

      {order.productionOverride && !order.paidAt && (
        <div
          data-testid="production-override"
          className="rounded-lg border border-warning/40 bg-warning/10 p-4 text-sm space-y-1"
        >
          <div className="flex items-center gap-2 font-semibold text-foreground">
            <AlertTriangle className="h-4 w-4 shrink-0 text-warning" />
            <span>Sent to production before payment</span>
          </div>
          <p className="text-xs text-muted-foreground">
            “{order.productionOverride.reason}”
            {order.productionOverride.by ? ` — ${order.productionOverride.by}` : ''}
            {order.productionOverride.at ? `, ${new Date(order.productionOverride.at).toLocaleString()}` : ''}
          </p>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-muted-foreground">Record the payment once it arrives.</p>
            {!['cancelled', 'refunded'].includes(order.status) && (
              <button
                onClick={() => setIsRecordPaymentOpen(true)}
                className="btn-secondary text-xs px-2 py-1"
                data-testid="record-payment-after-override"
              >
                Record payment
              </button>
            )}
          </div>
        </div>
      )}

      <ResolveReconciliationDialog
        open={resolvingFlag !== null}
        summary={resolvingFlag ? reconciliationSummary(resolvingFlag) : ''}
        onSubmit={handleResolveReconciliation}
        onClose={() => setResolvingFlag(null)}
      />

      {openReconciliation.length > 0 && (
        <div
          data-testid="payment-reconciliation"
          className="rounded-lg border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive space-y-2"
        >
          <div className="flex items-center gap-2 font-semibold">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>Payment Reconciliation / Manual Refund Required</span>
          </div>
          <ul className="space-y-2 pl-6 list-disc">
            {openReconciliation.map((item, idx) => (
              <li key={item.id || item.paymentId || idx} className="space-y-0.5">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="font-medium">{reconciliationSummary(item)}</div>
                  {item.id && (
                    <button
                      type="button"
                      onClick={() => setResolvingFlag(item)}
                      className="btn-secondary text-xs px-2 py-1 text-foreground"
                      data-testid={`resolve-reconciliation-${item.id}`}
                    >
                      Mark resolved
                    </button>
                  )}
                </div>
                <p className="text-xs text-destructive/90">{item.instructions}</p>
                {(item.paymentId || item.intentId || item.gatewayPaymentId) && (
                  <p className="text-xs font-mono text-destructive/80">
                    {[
                      item.paymentId ? `paymentId=${item.paymentId}` : null,
                      item.intentId ? `intentId=${item.intentId}` : null,
                      item.gatewayPaymentId ? `gatewayPaymentId=${item.gatewayPaymentId}` : null,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </p>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {resolvedReconciliation.length > 0 && (
        <div
          data-testid="payment-reconciliation-resolved"
          className="rounded-lg border border-border bg-muted/40 p-4 text-sm space-y-2"
        >
          <div className="flex items-center gap-2 font-semibold text-foreground">
            <CheckCircle className="h-4 w-4 shrink-0 text-success" />
            <span>Resolved payment issues</span>
          </div>
          <ul className="space-y-2 pl-6 list-disc text-muted-foreground">
            {resolvedReconciliation.map((item, idx) => (
              <li key={item.id || item.paymentId || idx} className="space-y-0.5">
                <div className="font-medium text-foreground">{reconciliationSummary(item)}</div>
                <p className="text-xs">“{item.resolutionNote}”</p>
                <p className="text-xs">
                  Resolved{item.resolvedBy ? ` by ${item.resolvedBy}` : ''}
                  {item.resolvedAt ? ` · ${new Date(item.resolvedAt).toLocaleString()}` : ''}
                </p>
              </li>
            ))}
          </ul>
        </div>
      )}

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
            const isDone = i <= currentStatusIndex;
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
          {(() => {
            const detailName = order.billingName || order.customer?.name;
            const detailCompany = order.billingCompany || order.customer?.company;
            const detailEmail = order.contactEmail || order.customer?.email;
            const detailPhone = order.contactPhone || order.customer?.phone;
            const detailAddressParts = [
              order.deliveryLine1 || order.customer?.address,
              order.deliveryLine2,
              order.deliveryCity || order.customer?.city,
              order.deliveryState || order.customer?.state,
              order.deliveryPincode || order.customer?.pincode,
              order.deliveryCountry,
            ].filter(Boolean);
            const hasDetailContact = Boolean(
              order.customer || detailName || detailCompany || detailEmail || detailPhone || detailAddressParts.length > 0
            );
            return (
              <div className="card-industrial p-5">
                <h2 className="font-semibold text-foreground mb-4 flex items-center gap-2">
                  <User className="h-4 w-4 text-primary" />
                  Customer Details
                </h2>
                {hasDetailContact ? (
                  <div className="grid gap-4 sm:grid-cols-2">
                    <div className="flex items-start gap-3">
                      <User className="h-4 w-4 text-muted-foreground mt-0.5" />
                      <div>
                        <p className="text-sm font-medium text-foreground">{detailName || '—'}</p>
                        <p className="text-xs text-muted-foreground">Full Name</p>
                      </div>
                    </div>
                    {detailCompany && (
                      <div className="flex items-start gap-3">
                        <Building2 className="h-4 w-4 text-muted-foreground mt-0.5" />
                        <div>
                          <p className="text-sm font-medium text-foreground">{detailCompany}</p>
                          <p className="text-xs text-muted-foreground">Company</p>
                        </div>
                      </div>
                    )}
                    {detailEmail && (
                      <div className="flex items-start gap-3">
                        <Mail className="h-4 w-4 text-muted-foreground mt-0.5" />
                        <div>
                          <p className="text-sm font-medium text-foreground">{detailEmail}</p>
                          <p className="text-xs text-muted-foreground">Email</p>
                        </div>
                      </div>
                    )}
                    {detailPhone && (
                      <div className="flex items-start gap-3">
                        <Phone className="h-4 w-4 text-muted-foreground mt-0.5" />
                        <div>
                          <p className="text-sm font-medium text-foreground">{detailPhone}</p>
                          <p className="text-xs text-muted-foreground">Phone</p>
                        </div>
                      </div>
                    )}
                    {detailAddressParts.length > 0 && (
                      <div className="flex items-start gap-3 sm:col-span-2">
                        <MapPin className="h-4 w-4 text-muted-foreground mt-0.5" />
                        <div>
                          <p className="text-sm font-medium text-foreground">
                            {detailAddressParts.join(', ')}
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
            );
          })()}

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
                  const isUnprintable = isItemUnprintable(item);
                  const needsQuote = unpricedItems.includes(item) && !isUnprintable;
                  const material = item.materialName || item.jobItem?.material?.name;
                  const color = item.color || item.jobItem?.color;
                  const process = item.processName || item.jobItem?.processName || 'FDM';
                  const infill = item.infillLabel || (item.jobItem?.infillOption?.percent != null ? `${item.jobItem.infillOption.percent}%` : undefined);
                  const precision = item.precisionLabel;
                  // Show the part the way the customer oriented and priced it (#369).
                  const rotationDeg = itemRotationDeg(item);

                  return (
                    <div
                      key={item.id}
                      className={cn(
                        "flex items-start gap-4 p-4 transition-all rounded-xl",
                        isUnprintable && "opacity-60 bg-muted/20 border border-destructive/20 grayscale-[25%]"
                      )}
                    >
                      <div
                        onClick={() => modelUrl && setViewingModel({ url: modelUrl, name: fileName, rotationDeg })}
                        title={modelUrl ? 'Click to view 3D model' : undefined}
                        className={cn(
                          'h-12 w-12 rounded-xl bg-card border border-border overflow-hidden shrink-0 flex items-center justify-center relative group mt-0.5',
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
                        {/* DFM result and review status */}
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
                          {isUnprintable ? (
                            <span
                              data-testid={`unprintable-badge-${item.id}`}
                              className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-semibold text-xs bg-destructive/10 text-destructive border border-destructive/20"
                            >
                              <XCircle className="h-3 w-3" /> Cannot be printed
                            </span>
                          ) : item.reviewReason ? (
                            <span className="text-amber-700 dark:text-amber-400">{plainText(item.reviewReason)}</span>
                          ) : null}
                        </div>

                        {/* Unprintable note callout box */}
                        {isUnprintable && (item.operatorNotes || item.reviewReason) && (
                          <div
                            data-testid={`cannot-print-note-${item.id}`}
                            className="mt-3 rounded-xl border border-destructive/30 bg-destructive/5 p-3.5 text-xs text-foreground"
                          >
                            <div className="flex items-center gap-1.5 font-semibold text-destructive mb-1">
                              <AlertTriangle className="h-4 w-4 shrink-0" />
                              <span>Review Note (Why it cannot be printed):</span>
                            </div>
                            <p className="text-foreground/90 leading-relaxed whitespace-pre-line pl-5">
                              {item.operatorNotes || (item.reviewReason?.startsWith('Cannot be printed: ') ? item.reviewReason.replace('Cannot be printed: ', '') : item.reviewReason)}
                            </p>
                          </div>
                        )}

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
                      <div className="text-right shrink-0 flex flex-col items-end justify-between min-h-[4.5rem]">
                        <div>
                          {isUnprintable ? (
                            <p className="text-xs font-semibold text-destructive">Cannot Print · ₹0.00</p>
                          ) : needsQuote ? (
                            <p className="text-xs font-semibold text-amber-700 dark:text-amber-400">Needs a quote</p>
                          ) : (
                            <p className="font-mono font-semibold text-foreground">
                              {formatINR((item.totalPrice || 0), false)}
                            </p>
                          )}
                          <p className="text-xs text-muted-foreground">
                            Qty: {item.quantity}
                            {item.unitPrice > 0 && !isUnprintable ? ` · ${formatINR(item.unitPrice, false)}/ea` : ''}
                          </p>
                        </div>
                        <div className="flex items-center gap-2 mt-2.5">
                          {isPriceLocked ? (
                            <span
                              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs text-muted-foreground bg-muted/60 rounded-lg border border-border/70 cursor-not-allowed font-medium"
                              title={
                                isPaidOrFulfilling
                                  ? "Pricing is locked: this order is already paid / in production."
                                  : "Pricing is locked: quote has already been declared to the customer. Click 'Recall Quote to Revise' below to make changes."
                              }
                            >
                              <Lock className="h-3.5 w-3.5" />
                              {isPaidOrFulfilling ? "Pricing Locked" : "Quote Declared"}
                            </span>
                          ) : (
                            <>
                              <button
                                type="button"
                                data-testid={`price-item-btn-${item.id}`}
                                onClick={() => handleOpenPricingModal(item)}
                                className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border border-primary/30 bg-primary/10 text-primary hover:bg-primary/20 hover:border-primary/50 transition-all shadow-sm"
                                title="Set or update part price after engineering review"
                              >
                                <IndianRupee className="h-3.5 w-3.5" />
                                {item.totalPrice > 0 ? 'Edit Price' : 'Price Part'}
                              </button>
                              <button
                                type="button"
                                data-testid={`cannot-print-btn-${item.id}`}
                                onClick={() => handleOpenCannotPrintModal(item)}
                                className={cn(
                                  "inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border transition-all shadow-sm",
                                  isUnprintable
                                    ? "border-destructive/40 bg-destructive/10 text-destructive hover:bg-destructive/20 hover:border-destructive/60"
                                    : "border-border bg-background text-muted-foreground hover:text-destructive hover:border-destructive/30 hover:bg-destructive/5"
                                )}
                                title="Mark part as unprintable and provide explanation note"
                              >
                                <XCircle className="h-3.5 w-3.5" />
                                {isUnprintable ? 'Edit Note' : 'Cannot Print'}
                              </button>
                            </>
                          )}
                        </div>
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
              <div className="p-4 bg-muted/30 border-t border-border flex flex-col sm:flex-row items-center justify-between gap-3 text-sm" data-testid="quote-with-customer">
                <span className="flex items-center gap-2 text-primary font-medium">
                  <Clock className="h-4 w-4" /> Quote has been declared to customer ({formatINR(order.totalAmount, false)}). Waiting for customer acceptance.
                </span>
                <div className="flex items-center gap-2.5">
                  <button
                    type="button"
                    onClick={handleRecallQuote}
                    disabled={recallingQuote}
                    className="btn-secondary text-xs flex items-center gap-1.5 shrink-0"
                    title="Recall the quote to edit prices or part review notes"
                  >
                    {recallingQuote ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RotateCcw className="h-3.5 w-3.5" />}
                    Recall Quote to Revise
                  </button>
                  <button
                    type="button"
                    onClick={handleDirectApproveQuote}
                    disabled={approvingQuote || !isOrderPriced}
                    className="btn-primary text-xs flex items-center gap-1.5 shrink-0 disabled:opacity-50 disabled:cursor-not-allowed"
                    title={!isOrderPriced ? "Cannot approve an order with ₹0 subtotal or unpriced printable parts" : "Customer approved price verbally or via email"}
                  >
                    {approvingQuote ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <CheckCircle className="h-3.5 w-3.5 text-emerald-600" />}
                    Mark Approved (Customer Agreed)
                  </button>
                </div>
              </div>
            ) : order.items.length > 0 && !hasPrintableParts && (order.status === 'placed' || order.status === 'model_confirmed' || order.status === 'confirmed') ? (
              // Every part is Cannot Print (#574): nothing to quote, and the
              // server refuses to send, approve or charge a Rs 0 order.
              <div className="p-4 bg-muted/30 border-t border-border text-xs text-amber-700 dark:text-amber-400 font-medium" data-testid="all-cannot-print">
                Every part is marked Cannot Print, so there is nothing to quote. Cancel the order from the status menu: the customer is emailed why each part can't be printed.
              </div>
            ) : order.reviewBeforePayment && !order.paidAt && !order.sentToProductionAt
              && (order.status === 'quote_approved' || order.status === 'pending_payment') ? (
              // Accepted but not paid: staff can take the quote back if the
              // customer abandoned checkout (#577; the server allows it since
              // #509 and refuses while a checkout is still open or paid).
              <div className="p-4 bg-muted/30 border-t border-border flex flex-col sm:flex-row items-center justify-between gap-3 text-sm" data-testid="quote-accepted-awaiting-payment">
                <span className="flex items-center gap-2 text-foreground">
                  <Clock className="h-4 w-4" /> The customer accepted the quote ({formatINR(order.totalAmount, false)}) and hasn't paid yet. If they abandoned checkout, recall the quote to revise it. A checkout opened in the last 30 minutes blocks this.
                </span>
                <button
                  type="button"
                  onClick={handleRecallQuote}
                  disabled={recallingQuote}
                  className="btn-secondary text-xs flex items-center gap-1.5 shrink-0"
                  title="Take the accepted quote back to revise it"
                >
                  {recallingQuote ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RotateCcw className="h-3.5 w-3.5" />}
                  Recall Quote to Revise
                </button>
              </div>
            ) : order.items.length > 0 && (order.status === 'placed' || order.status === 'model_confirmed' || order.status === 'confirmed') && (
              <div className="p-4 bg-muted/30 border-t border-border flex flex-wrap items-center justify-between gap-3">
                <div className="text-xs text-muted-foreground">
                  {unpricedItems.length > 0 ? (
                    <span className="text-amber-700 dark:text-amber-400 font-medium">
                      {unpricedItems.length} unpriced part(s) remaining. Price all parts to send the quote.
                    </span>
                  ) : (
                    <span className="text-emerald-700 dark:text-emerald-400 font-medium flex items-center gap-1">
                      <CheckCircle className="h-3.5 w-3.5" /> All parts reviewed{unprintableItems.length > 0 ? '' : ' & priced'}! Ready to send to customer.
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2.5">
                  {unpricedItems.length === 0 && (
                    <>
                      <button
                        type="button"
                        onClick={handleDirectApproveQuote}
                        disabled={approvingQuote || !isOrderPriced}
                        className="btn-secondary text-xs flex items-center gap-1.5 disabled:opacity-50 disabled:cursor-not-allowed"
                        title={!isOrderPriced ? "Cannot approve an order with ₹0 subtotal or unpriced printable parts" : "If the customer already agreed to this price verbally or via email"}
                      >
                        {approvingQuote ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <CheckCircle className="h-3.5 w-3.5 text-emerald-600" />}
                        Mark Approved (Customer Agreed)
                      </button>
                      <button
                        type="button"
                        onClick={handleSendQuoteToCustomer}
                        disabled={sendingQuote}
                        className="btn-primary flex items-center gap-2 shadow-sm disabled:opacity-50"
                      >
                        {sendingQuote ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
                        Send Quote to Customer
                      </button>
                    </>
                  )}
                  <button onClick={handleApprove} className={unpricedItems.length === 0 ? "btn-secondary text-xs" : "btn-primary"}>
                    {order.reviewStage === 'quote_rejected' ? 'Create Revised Quote' : 'Approve & Create Quote'}
                  </button>
                </div>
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
                {printableItems.length - unpricedItems.length} of {printableItems.length} {unprintableItems.length > 0 ? 'printable ' : ''}parts priced.{' '}
                {unpricedItems.map((i) => i.fileName || 'A part').join(', ')}{' '}
                {unpricedItems.length === 1 ? 'needs' : 'need'} a price in the quote and {unpricedItems.length === 1 ? 'is' : 'are'} not in the total below.
              </p>
            )}
            {unprintableItems.length > 0 && (
              <p className="text-xs text-destructive flex items-center gap-1.5" data-testid="unprintable-parts-note">
                <XCircle className="h-3.5 w-3.5 shrink-0" />
                <span>
                  {unprintableItems.length} {unprintableItems.length === 1 ? 'part marked' : 'parts marked'} as cannot print (excluded from total).
                </span>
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
              {(() => {
                const isDeliveryEditable =
                  order.deliveryMethod !== 'pickup' &&
                  !['paid', 'confirmed', 'in_production', 'quality_check', 'ready', 'shipped', 'delivered', 'cancelled', 'refunded', 'quote_approved'].includes(order.status) &&
                  order.reviewStage !== 'quote_sent';
                if (isDeliveryEditable) {
                  return (
                    <div className="flex items-center justify-between gap-2">
                      <label htmlFor="order-delivery-cost-input" className="text-muted-foreground whitespace-nowrap">
                        Delivery (₹)
                      </label>
                      <div className="flex items-center gap-1.5">
                        <input
                          id="order-delivery-cost-input"
                          data-testid="order-delivery-cost-input"
                          type="number"
                          min="0"
                          step="0.01"
                          inputMode="decimal"
                          value={deliveryDraft}
                          onChange={(e) => setDeliveryDraft(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') handleSaveDeliveryCost();
                          }}
                          placeholder="0.00"
                          disabled={savingDelivery}
                          className="input-field h-8 w-24 px-2 py-1 text-right font-mono text-sm"
                        />
                        <button
                          type="button"
                          onClick={handleSaveDeliveryCost}
                          disabled={savingDelivery}
                          data-testid="save-delivery-cost-btn"
                          className="btn-secondary h-8 rounded-md px-2.5 py-1 text-xs whitespace-nowrap"
                        >
                          {savingDelivery ? 'Saving…' : 'Save'}
                        </button>
                      </div>
                    </div>
                  );
                }
                if (order.deliveryCost > 0) {
                  return (
                    <div className="flex justify-between">
                      <span className="text-muted-foreground">Delivery</span>
                      <span className="font-mono">{formatINR(order.deliveryCost, false)}</span>
                    </div>
                  );
                }
                return null;
              })()}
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
              {order.paymentRecord ? (
                <p className="text-xs text-success" data-testid="payment-record">
                  Paid by {order.paymentRecord.method.replace('_', ' ')} · ref {order.paymentRecord.reference}
                  {' '}· {formatINR(order.paymentRecord.amount, false)}
                  {order.paymentRecord.by ? ` · recorded by ${order.paymentRecord.by}` : ''}
                </p>
              ) : order.paidAt ? (
                <p className="text-xs text-success" data-testid="payment-record">
                  Paid online · {new Date(order.paidAt).toLocaleString()}
                </p>
              ) : null}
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
                    {unpricedItems.length > 0 && ` (${printableItems.length - unpricedItems.length} priced)`}
                    {unprintableItems.length > 0 && ` (${unprintableItems.length} cannot print)`}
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

      <AlertDialog open={isAgreedOpen} onOpenChange={setIsAgreedOpen}>
        <AlertDialogContent className="bg-card border-border text-foreground shadow-elevated rounded-2xl">
          <AlertDialogHeader>
            <AlertDialogTitle className="text-foreground">Mark {order.orderNumber} approved for the customer</AlertDialogTitle>
            <AlertDialogDescription asChild>
              <div className="space-y-3 text-sm text-muted-foreground">
                <p>This accepts {formatINR(order.totalAmount, false)} on the customer's behalf and unlocks payment. It is recorded on the order.</p>
                <label htmlFor="agreed-via" className="block">How did the customer agree?</label>
                <select
                  id="agreed-via"
                  data-testid="agreed-via"
                  value={agreedVia}
                  onChange={(e) => setAgreedVia(e.target.value)}
                  className="input-field w-full"
                >
                  <option value="">Choose…</option>
                  <option value="phone">Phone call</option>
                  <option value="email">Email</option>
                  <option value="whatsapp">WhatsApp</option>
                  <option value="in_person">In person</option>
                  <option value="other">Other</option>
                </select>
                <label htmlFor="agreed-note" className="block">
                  Note {agreedVia === 'other' ? '(required)' : '(optional)'}
                </label>
                <input
                  id="agreed-note"
                  data-testid="agreed-note"
                  value={agreedNote}
                  onChange={(e) => setAgreedNote(e.target.value)}
                  maxLength={500}
                  className="input-field w-full"
                  placeholder="e.g. Agreed on a call with Priya, 28 Nov"
                />
              </div>
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              data-testid="confirm-agreed"
              disabled={!agreedVia || (agreedVia === 'other' && !agreedNote.trim()) || approvingQuote}
              onClick={(e) => {
                e.preventDefault();
                void confirmDirectApproveQuote();
              }}
            >
              {approvingQuote ? 'Approving...' : 'Mark approved'}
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
        <Dialog open={!!viewingModel} onOpenChange={(open) => !open && setViewingModel(null)}>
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

      {/* Price Part Dialog */}
      <Dialog open={!!pricingItem} onOpenChange={(open) => !open && setPricingItem(null)}>
        <DialogContent className="max-w-lg bg-card border-border text-foreground shadow-elevated rounded-2xl p-6 sm:p-7">
          <div className="space-y-5">
            {/* Header */}
            <div className="flex items-start gap-3.5">
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-primary/15 text-primary ring-4 ring-primary/10">
                <IndianRupee className="h-6 w-6" />
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2.5 flex-wrap">
                  <h3 className="text-lg font-semibold text-foreground tracking-tight">
                    {pricingItem && pricingItem.totalPrice > 0 ? 'Update Part Price' : 'Set Part Price'}
                  </h3>
                  <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-mono font-medium bg-muted text-muted-foreground border border-border">
                    {pricingItem?.fileName}
                  </span>
                </div>
                <p className="text-xs text-muted-foreground mt-1 leading-normal">
                  Enter unit price after manual CAD inspection. Order totals and 18% GST will be recalculated automatically.
                </p>
              </div>
            </div>

            {/* Part Specs card */}
            <div className="rounded-xl bg-muted/30 border border-border/70 p-3.5 text-xs grid grid-cols-3 gap-2">
              <div>
                <span className="text-muted-foreground block text-[11px]">Quantity</span>
                <span className="font-semibold text-foreground text-sm">{pricingItem?.quantity || 1} unit(s)</span>
              </div>
              <div>
                <span className="text-muted-foreground block text-[11px]">Material</span>
                <span className="font-medium text-foreground truncate block">{pricingItem?.materialName || 'Standard PLA'}</span>
              </div>
              <div>
                <span className="text-muted-foreground block text-[11px]">Infill / Precision</span>
                <span className="font-medium text-foreground truncate block">{pricingItem?.infillLabel || 'Standard'}</span>
              </div>
            </div>

            {pricingItem && isItemUnprintable(pricingItem) && (
              <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-700 dark:text-amber-400 flex items-start gap-2">
                <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                <p className="leading-relaxed">
                  <strong>Notice:</strong> This part is currently marked as unprintable. Saving a unit price will clear the unprintable flag and restore it to regular production flow.
                </p>
              </div>
            )}

            {/* Input */}
            <div className="space-y-1.5">
              <label htmlFor="unit-price-input" className="text-xs font-medium text-foreground flex justify-between">
                <span>Unit Price (₹ per unit, excl. GST)</span>
                <span className="text-primary text-[11px] font-medium">Required</span>
              </label>
              <div className="relative">
                <span className="absolute left-3.5 top-1/2 -translate-y-1/2 text-muted-foreground font-mono text-base font-semibold">₹</span>
                <input
                  id="unit-price-input"
                  data-testid="unit-price-input"
                  type="number"
                  min="0"
                  step="0.01"
                  value={unitPriceDraft}
                  onChange={(e) => setUnitPriceDraft(e.target.value)}
                  placeholder="0.00"
                  className="input-field w-full pl-9 pr-4 py-2.5 font-mono text-base font-semibold text-foreground"
                  autoFocus
                />
              </div>
            </div>

            {/* Computed Item Total preview card */}
            <div className="rounded-xl border border-border/80 bg-muted/20 p-4 space-y-2 text-xs">
              <div className="flex justify-between text-muted-foreground">
                <span>Item Subtotal ({pricingItem?.quantity || 1} × ₹{parseFloat(unitPriceDraft) || 0})</span>
                <span className="font-mono font-medium text-foreground">
                  {formatINR(((parseFloat(unitPriceDraft) || 0) * (pricingItem?.quantity || 1)), false)}
                </span>
              </div>
              <div className="flex justify-between text-muted-foreground">
                <span>Estimated 18% GST</span>
                <span className="font-mono">
                  {formatINR(((parseFloat(unitPriceDraft) || 0) * (pricingItem?.quantity || 1) * 0.18), false)}
                </span>
              </div>
              <div className="flex justify-between pt-2 border-t border-border font-semibold text-foreground text-sm">
                <span>Item Total (incl. GST)</span>
                <span className="font-mono text-primary font-bold text-base">
                  {formatINR(((parseFloat(unitPriceDraft) || 0) * (pricingItem?.quantity || 1) * 1.18), false)}
                </span>
              </div>
            </div>

            {priceError && (
              <p className="text-xs text-destructive rounded-lg bg-destructive/10 border border-destructive/20 p-3" role="alert">
                {priceError}
              </p>
            )}

            {/* Footer */}
            <div className="pt-3 border-t border-border flex items-center justify-end gap-3">
              <button
                type="button"
                onClick={() => setPricingItem(null)}
                disabled={savingPrice}
                className="btn-secondary text-sm px-4 py-2"
              >
                Cancel
              </button>
              <button
                type="button"
                data-testid="save-price-btn"
                onClick={handleSavePrice}
                disabled={savingPrice || !unitPriceDraft.trim()}
                className="btn-primary text-sm px-5 py-2 flex items-center gap-2 shadow-sm"
              >
                {savingPrice ? <Loader2 className="h-4 w-4 animate-spin" /> : <IndianRupee className="h-4 w-4" />}
                Save Price
              </button>
            </div>
          </div>
        </DialogContent>
      </Dialog>

      {/* Cannot Print / Review Failed Dialog */}
      <Dialog open={!!cannotPrintItem} onOpenChange={(open) => !open && setCannotPrintItem(null)}>
        <DialogContent className="max-w-xl bg-card border-border text-foreground shadow-elevated rounded-2xl p-6 sm:p-7">
          <div className="space-y-5">
            {/* Header with visual anchor */}
            <div className="flex items-start gap-3.5">
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-destructive/15 text-destructive ring-4 ring-destructive/10">
                <XCircle className="h-6 w-6" />
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2.5 flex-wrap">
                  <h3 className="text-lg font-semibold text-foreground tracking-tight">
                    Mark Model as Cannot Print
                  </h3>
                  <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-mono font-medium bg-muted text-muted-foreground border border-border">
                    {cannotPrintItem?.fileName}
                  </span>
                </div>
                <p className="text-xs text-muted-foreground mt-1 leading-normal">
                  Describe why this model cannot be printed. This note is permanently saved on the order item and displayed to both staff and the customer.
                </p>
              </div>
            </div>

            {/* Preset reason tags */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-foreground">Common Failure Reasons</span>
                <span className="text-[11px] text-muted-foreground">Click to insert explanation</span>
              </div>
              <div className="flex flex-wrap gap-2">
                {CANNOT_PRINT_PRESETS.map((preset) => {
                  const isSelected = cannotPrintNoteDraft.includes(preset.text);
                  return (
                    <button
                      key={preset.id}
                      type="button"
                      onClick={() => {
                        setCannotPrintNoteDraft((prev) => {
                          if (!prev.trim()) return preset.text;
                          if (prev.includes(preset.text)) return prev;
                          return `${prev.trim()}\n• ${preset.text}`;
                        });
                      }}
                      className={cn(
                        "text-xs px-3 py-1.5 rounded-lg border transition-all text-left flex items-center gap-1.5 select-none",
                        isSelected
                          ? "border-destructive/40 bg-destructive/10 text-destructive font-medium shadow-sm"
                          : "border-border/80 bg-muted/40 hover:bg-muted text-muted-foreground hover:text-foreground hover:border-border"
                      )}
                    >
                      <span className="text-destructive font-bold text-xs">{isSelected ? "✓" : "+"}</span>
                      <span>{preset.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Note textarea */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <label htmlFor="cannot-print-note" className="text-xs font-medium text-foreground">
                  Reason &amp; Guidance for Customer
                </label>
                <span className="text-destructive text-xs font-medium">Required</span>
              </div>
              <textarea
                id="cannot-print-note"
                data-testid="cannot-print-note-input"
                rows={5}
                maxLength={1000}
                value={cannotPrintNoteDraft}
                onChange={(e) => setCannotPrintNoteDraft(e.target.value)}
                placeholder="Explain why this model cannot be printed and what the customer should adjust (e.g. Wall thickness at base is under 0.4mm, causing slicer toolpath failures; customer needs to thicken walls to at least 0.8mm)..."
                className="input-field w-full min-h-[140px] p-3.5 text-sm font-sans leading-relaxed resize-none focus:ring-2 focus:ring-destructive/30 focus:border-destructive"
                autoFocus
              />
              <div className="flex items-center justify-between text-[11px] text-muted-foreground pt-0.5">
                <span>Provide actionable details so the customer knows how to fix their CAD model.</span>
                <span className={cn(cannotPrintNoteDraft.length >= 900 ? "text-amber-500 font-semibold" : "")}>
                  {cannotPrintNoteDraft.length} / 1000
                </span>
              </div>
            </div>

            {cannotPrintError && (
              <p className="text-xs text-destructive rounded-lg bg-destructive/10 border border-destructive/20 p-3" role="alert">
                {cannotPrintError}
              </p>
            )}

            {/* Footer */}
            <div className="pt-3 border-t border-border flex items-center justify-end gap-3">
              <button
                type="button"
                onClick={() => setCannotPrintItem(null)}
                disabled={savingCannotPrint}
                className="btn-secondary text-sm px-4 py-2"
              >
                Cancel
              </button>
              <button
                type="button"
                data-testid="confirm-cannot-print-btn"
                onClick={handleSaveCannotPrint}
                disabled={savingCannotPrint || !cannotPrintNoteDraft.trim()}
                className="bg-destructive hover:bg-destructive/90 text-destructive-foreground rounded-lg px-5 py-2 font-medium text-sm flex items-center gap-2 shadow-sm transition-all disabled:opacity-50"
              >
                {savingCannotPrint ? <Loader2 className="h-4 w-4 animate-spin" /> : <XCircle className="h-4 w-4" />}
                Confirm Cannot Print
              </button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
