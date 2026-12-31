import { useEffect, useState, useMemo, useRef, lazy, Suspense } from 'react';
import { useParams, useNavigate, useSearchParams, Link } from 'react-router-dom';
import { toast } from '@/hooks/use-toast';
import { getAuthHeaders, extractErrorMessage } from '@/lib/api';
import { formatDate } from '@/lib/formatDate';
import { openRazorpayCheckout, pollForOrderPaid } from '@/lib/razorpay';
import { getCleanModelUrl, fileCacheKey, withDownloadName } from '@/lib/blobRegistry';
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
  Box,
  Layers,
  Gauge,
  Clock3,
  Scale,
  Download,
  Sparkles,
  Sliders,
  Maximize2,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { AcceptQuoteDialog, type AcceptDelivery } from '@/components/customer/AcceptQuoteDialog';
import { formatINR } from '@/lib/money';
import { CONTACT_EMAIL } from '@/lib/contact';
import { useOnlinePayments, OFFLINE_PAYMENT_NOTE } from '@/lib/checkoutMode';
import { useCustomerAuthStore } from '@/store/authStore';
import { AuthModal } from '@/components/auth/AuthModal';
import {
  claimQuote,
  forgetQuoteClaim,
  isFinalClaimError,
  stripClaimFromAddressBar,
  takeQuoteClaim,
} from '@/lib/quoteClaim';

// Must match apps/backend/app/services/quote_rejection.py REJECTION_REASONS.
const REJECTION_REASONS: Array<{ code: string; label: string }> = [
  { code: 'price_too_high', label: 'Price too high' },
  { code: 'lead_time_too_long', label: 'Lead time too long' },
  { code: 'requirements_changed', label: 'Requirements changed' },
  { code: 'ordered_elsewhere', label: 'Ordered elsewhere' },
  { code: 'other', label: 'Other' },
];

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

// An accepted quote's order can be paid while it is quote_approved (just
// accepted) or pending_payment (payment started); see services/payments.
const PAYABLE_ORDER_STATUSES = new Set(['quote_approved', 'pending_payment']);
const PAID_ORDER_STATUSES = new Set(['paid', 'confirmed', 'in_production', 'quality_check', 'ready', 'shipped', 'delivered']);

const ModelViewer = lazy(() =>
  import('@/components/quote/ModelViewer').then((m) => ({ default: m.ModelViewer }))
);

interface QuoteLineItem {
  id: string;
  /** Parts of the order this quote leaves out, with the reason. */
  excludedParts?: { fileName: string | null; reason: string }[];
  /** Priced by staff, not from an automatic slice. */
  pricedByHand?: boolean;
  status: 'draft' | 'sent' | 'accepted' | 'rejected';
  quantity: number;
  color?: string;
  calculatedPrice: number;
  taxAmount: number;
  shippingPrice: number;
  folderPath?: string;
  fileName?: string;
  fileUrl?: string;
  dimensions?: { x: number; y: number; z: number };
  volumeMm3?: number;
  infillLabel?: string;
  infillPercent?: number;
  precisionLabel?: string;
  precisionId?: string;
  printTimeSeconds?: number;
  filamentGrams?: number;
  layers?: number;
  supportType?: string;
  supportDensity?: number;
  rotationDeg?: [number, number, number];
  createdAt: string;
  expiresAt?: string;
  material?: { id: string; name: string };
  process?: { id: string; name: string };
  order?: { id: string; orderNumber: string; status: string };
  customer?: {
    name?: string; email?: string; phone?: string; company?: string | null;
    address?: string | null; city?: string | null; state?: string | null; pincode?: string | null;
  };
}

function formatPrintTime(seconds?: number): string {
  if (!seconds || seconds <= 0) return '—';
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (hours > 0 && minutes > 0) return `${hours}h ${minutes}m`;
  if (hours > 0) return `${hours}h`;
  return `${minutes}m`;
}

function formatVolume(volumeMm3?: number): string {
  if (!volumeMm3 || volumeMm3 <= 0) return '—';
  const cm3 = volumeMm3 / 1000;
  return `${cm3.toFixed(1)} cm³`;
}

function formatDimensions(dim?: { x: number; y: number; z: number }): string {
  if (!dim || !dim.x || !dim.y || !dim.z) return '—';
  return `${dim.x} × ${dim.y} × ${dim.z} mm`;
}

interface CustomLineItem {
  id?: string;
  description: string;
  category: string;
  quantity: number;
  unitPrice: number;
  totalPrice: number;
}

interface QuoteGroup {
  id: string;
  items: QuoteLineItem[];
  status: 'draft' | 'sent' | 'accepted' | 'rejected';
  subtotal: number;
  partsSubtotal?: number;
  customLineItems?: CustomLineItem[];
  customServicesSubtotal?: number;
  grossSubtotal?: number;
  discountPercent?: number;
  discountReason?: string | null;
  discountAmount?: number;
  discountedSubtotal?: number;
  taxAmount: number;
  shippingPrice: number;
  totalAmount?: number;
  /** No order yet (#566): shippingPrice is the courier figure, charged only
   *  if the customer chooses delivery when they accept. */
  shippingIfDelivered?: boolean;
  /** What the customer pays if they collect the parts instead. */
  pickupTotal?: number;
  createdAt: string;
}

export default function QuoteDetailPage() {
  const onlinePayments = useOnlinePayments();
  const { id } = useParams();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  // The quote email's claim code (Metorite 1567): read once, then dropped
  // from the address bar (below). Kept in this tab until it's used, so it
  // survives signing in or creating an account.
  const [claim, setClaim] = useState(() => {
    const token = takeQuoteClaim(id, searchParams.get('claim'));
    return id && token ? { quoteId: id, token } : null;
  });
  const claimError = useRef<string | null>(null);
  const claimRun = useRef<Promise<void> | null>(null);
  // Signing in (on this page or another) changes it, and the page loads again.
  const sessionToken = useCustomerAuthStore((s) => s.token);
  const [needsSignIn, setNeedsSignIn] = useState(false);
  const [authTab, setAuthTab] = useState<'login' | 'register' | null>(null);
  const [quoteGroup, setQuoteGroup] = useState<QuoteGroup | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [acting, setActing] = useState(false);
  const [rejectOpen, setRejectOpen] = useState(false);
  const [rejectCode, setRejectCode] = useState('');
  const [rejectText, setRejectText] = useState('');
  const [paying, setPaying] = useState(false);
  const [acceptOpen, setAcceptOpen] = useState(false);
  // Which part the 3D preview and specs show (#433: always the first one).
  const [selectedIndex, setSelectedIndex] = useState(0);

  // silent: refresh the figures without the full-page loader, so an open
  // dialog (and what the customer typed in it) stays put.
  const fetchQuote = async ({ silent = false }: { silent?: boolean } = {}) => {
    if (!id) return;
    try {
      if (!silent) setLoading(true);
      setError(null);
      const res = await fetch(`${BACKEND}/api/quotes/groups/${id}`, { headers: getAuthHeaders() });
      if (res.status === 401) {
        setNeedsSignIn(true);
        return;
      }
      if (res.status === 403) {
        throw new Error(
          claimError.current ??
            "This quote isn't on your account. Sign in with the email address the quote was sent to, then open the link in the quote email again.",
        );
      }
      if (res.status === 404) throw new Error('This quote does not exist or has expired.');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setQuoteGroup(data);
    } catch (err: any) {
      if (!silent) setError(extractErrorMessage(err, "We couldn't load this quote. Refresh the page to try again."));
    } finally {
      if (!silent) setLoading(false);
    }
  };

  useEffect(() => {
    stripClaimFromAddressBar();
  }, []);

  // Claim the quote once, after sign-in, then load it.
  const runClaim = async (quoteId: string, token: string) => {
    try {
      await claimQuote(quoteId, token);
      forgetQuoteClaim();
      setClaim(null);
    } catch (err) {
      // A bad link or another account's address won't work on a retry.
      if (isFinalClaimError(err)) {
        forgetQuoteClaim();
        setClaim(null);
      }
      claimError.current = extractErrorMessage(err, "We couldn't link this quote to your account. Try again in a minute.");
    }
  };

  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    (async () => {
      if (!getAuthHeaders().Authorization) {
        setNeedsSignIn(true);
        setLoading(false);
        return;
      }
      setNeedsSignIn(false);
      setAuthTab(null);
      if (claim && claim.quoteId === id && !claimRun.current) {
        setLoading(true);
        claimRun.current = runClaim(id, claim.token);
      }
      if (claimRun.current) await claimRun.current;
      if (!cancelled) await fetchQuote();
    })();
    return () => {
      cancelled = true;
    };
  }, [id, sessionToken]);

  const updateStatus = async (
    target: 'accepted' | 'rejected',
    extra: { reasonCode?: string; reason?: string; delivery?: AcceptDelivery } = {},
  ) => {
    if (!id) return;
    try {
      setActing(true);
      const res = await fetch(`${BACKEND}/api/quotes/groups/${id}/status`, {
        method: 'PATCH',
        headers: { ...getAuthHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({ status: target, ...extra }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        // The shipping figure changed since the page loaded: show the new one.
        if (res.status === 409) await fetchQuote({ silent: true });
        throw new Error(body.detail || `HTTP ${res.status}`);
      }
      // The API returns the lines; the group's totals come from the group GET.
      setAcceptOpen(false);
      await fetchQuote();
      toast({
        title: target === 'accepted' ? 'Quote accepted' : 'Quote declined',
        description:
          target === 'accepted'
            ? (onlinePayments
              ? 'Your order has been created. You can pay for it on this page.'
              : 'Your order has been created. Our team will send you payment details.')
            : "Thanks for telling us why. Our team will follow up with a revised quote if we can.",
      });
      if (target === 'rejected') navigate('/quotes');
    } catch (err: any) {
      toast({
        title: "Couldn't update the quote",
        description: extractErrorMessage(err, 'Please try again.'),
        variant: 'destructive',
      });
    } finally {
      setActing(false);
    }
  };

  const payForOrder = async () => {
    const orderId = quoteGroup?.items[0]?.order?.id;
    if (!orderId) return;
    try {
      setPaying(true);
      const { data: intent } = await axios.post(
        // Mounted under /api (main.py); without it Pay was a 404.
        `${BACKEND}/api/orders/${orderId}/payment-intent`,
        {},
        { headers: getAuthHeaders() }
      );

      await openRazorpayCheckout(intent, {
        name: quoteGroup?.items[0]?.customer?.name,
        email: quoteGroup?.items[0]?.customer?.email,
        contact: quoteGroup?.items[0]?.customer?.phone,
      });

      const confirmed = await pollForOrderPaid(orderId, `${BACKEND}/api`);
      if (confirmed) {
        toast({ title: 'Payment received', description: 'Your order is confirmed.' });
        await fetchQuote();
      } else {
        toast({
          title: 'Payment received — confirming',
          description:
            "We're confirming your payment with the bank. This page will update once it's done.",
        });
      }
    } catch (err: any) {
      toast({
        title: 'Payment not completed',
        description:
          err?.message === 'Payment cancelled'
            ? 'Payment was cancelled. You can retry any time from this page.'
            : 'Something went wrong starting payment. Please try again.',
        variant: 'destructive',
      });
    } finally {
      setPaying(false);
    }
  };

  const quote = quoteGroup?.items[Math.min(selectedIndex, (quoteGroup?.items.length || 1) - 1)];
  const partName = (item: QuoteLineItem) =>
    item.fileName || (item.folderPath && fileCacheKey(item.folderPath).split('/').pop()) || 'Part Model';

  const resolvedModelUrl = useMemo(() => {
    if (!quote) return null;
    const rawUrl = quote.fileUrl || quote.folderPath || null;
    return getCleanModelUrl(rawUrl);
  }, [quote]);

  if (loading) {
    return (
      <div className="max-w-2xl mx-auto text-center py-24">
        <Loader2 className="h-10 w-10 animate-spin mx-auto text-primary" />
        <p className="text-sm text-muted-foreground mt-4">Loading quote details...</p>
      </div>
    );
  }

  if (needsSignIn) {
    return (
      <div className="max-w-md mx-auto text-center py-16">
        <div className="mx-auto h-20 w-20 rounded-md bg-muted flex items-center justify-center mb-6">
          <FileText className="h-10 w-10 text-muted-foreground" />
        </div>
        <h1 className="text-2xl font-bold text-foreground">Sign in to see your quote</h1>
        <p className="text-muted-foreground mt-2">
          Use the email address the quote was sent to. New here? Create an account with that address.
        </p>
        <div className="mt-6 flex flex-col sm:flex-row gap-3 justify-center">
          <button type="button" onClick={() => setAuthTab('login')} className="btn-primary">
            Sign in
          </button>
          <button type="button" onClick={() => setAuthTab('register')} className="btn-secondary">
            Create an account
          </button>
        </div>
        {authTab && (
          <AuthModal
            key={authTab}
            open
            defaultTab={authTab}
            onOpenChange={(open) => {
              if (!open) setAuthTab(null);
            }}
            description="Use the email address the quote was sent to."
          />
        )}
      </div>
    );
  }

  if (error || !quoteGroup || !quote) {
    return (
      <div className="max-w-2xl mx-auto text-center py-16">
        <div className="mx-auto h-20 w-20 rounded-2xl bg-muted flex items-center justify-center mb-6">
          <AlertCircle className="h-10 w-10 text-muted-foreground" />
        </div>
        <h1 className="text-2xl font-bold text-foreground">Quote Not Found</h1>
        <p className="text-muted-foreground mt-2">
          {error || "This quote doesn't exist or has expired"}
        </p>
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
    sent: { label: 'Awaiting your reply', color: 'bg-amber-500/10 text-amber-700 dark:text-amber-500', icon: Clock },
    accepted: { label: 'Accepted', color: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-500', icon: CheckCircle },
    rejected: { label: 'Declined', color: 'bg-destructive/10 text-destructive', icon: XCircle },
    cancelled: { label: 'Cancelled', color: 'bg-muted text-muted-foreground', icon: XCircle },
    expired: { label: 'Expired', color: 'bg-muted text-muted-foreground', icon: Clock },
  };

  const orderStatus = quote.order?.status;
  const orderAlreadyAccepted = !!orderStatus && (PAYABLE_ORDER_STATUSES.has(orderStatus) || PAID_ORDER_STATUSES.has(orderStatus));
  const orderCancelled = orderStatus === 'cancelled' || orderStatus === 'refunded';
  const status =
    quoteGroup.status === 'sent' && orderAlreadyAccepted
      ? 'accepted'
      : quoteGroup.status === 'sent' && orderCancelled
        ? 'cancelled'
        : isExpired && quoteGroup.status === 'sent'
          ? 'expired'
          : quoteGroup.status;
  const statusInfo = statusConfig[status];
  const StatusIcon = statusInfo.icon;

  const partsSubtotal = quoteGroup.partsSubtotal ?? quoteGroup.subtotal;
  const customLineItems = quoteGroup.customLineItems ?? [];
  const customServicesSubtotal = quoteGroup.customServicesSubtotal ?? 0;
  const discountPercent = quoteGroup.discountPercent ?? 0;
  const discountAmount = quoteGroup.discountAmount ?? 0;
  const hasBreakdownExtras = customLineItems.length > 0 || discountAmount > 0;
  const total = quoteGroup.totalAmount ?? (quoteGroup.subtotal + quoteGroup.taxAmount + quoteGroup.shippingPrice);
  const subtotal = quoteGroup.subtotal;
  // No order yet (#566): delivery is chosen when the customer accepts.
  const chooseDelivery = !!quoteGroup.shippingIfDelivered;
  const pickupTotal = quoteGroup.pickupTotal ?? subtotal + quoteGroup.taxAmount;
  const savedAddress = quote.customer && {
    line1: quote.customer.address || '',
    city: quote.customer.city || '',
    state: quote.customer.state || '',
    postalCode: quote.customer.pincode || '',
  };
  const isMultiFile = quoteGroup.items.length > 1;
  // Every line of a quote carries the same list; show it once.
  const excludedParts = quoteGroup.items.find((i) => i.excludedParts?.length)?.excludedParts ?? [];
  const displayName = isMultiFile ? `Project (${quoteGroup.items.length} files)` : (quote.fileName || (quote.folderPath && fileCacheKey(quote.folderPath).split('/').pop()) || 'Part Model');

  return (
    <div className="max-w-6xl mx-auto space-y-6 pb-12">
      {/* Top Header & Breadcrumbs */}
      <div className="space-y-3">
        <Link
          to="/quotes"
          className="inline-flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground transition-colors"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Quotes
        </Link>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-primary/10 border border-primary/20 shrink-0">
              <FileText className="h-5 w-5 text-primary" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2.5">
                <h1 className="text-xl sm:text-2xl font-bold text-foreground font-mono tracking-tight break-all">
                  {displayName}
                </h1>
                <span
                  className={cn(
                    'px-2.5 py-0.5 rounded-full text-xs font-medium inline-flex items-center gap-1 shrink-0',
                    statusInfo.color
                  )}
                >
                  <StatusIcon className="h-3 w-3" />
                  {statusInfo.label}
                </span>
                {quote.order?.orderNumber && (
                  <span className="px-2.5 py-0.5 rounded-full text-xs font-mono bg-muted text-muted-foreground">
                    Order {quote.order.orderNumber}
                  </span>
                )}
              </div>
              <p className="text-xs text-muted-foreground mt-0.5">
                {/* Who the quote is for (#375): company if given, else the person. */}
                {(quote.customer?.company || quote.customer?.name) && (
                  <>Prepared for {quote.customer?.company || quote.customer?.name} · </>
                )}
                Created on {formatDate(quote.createdAt)}
              </p>
            </div>
          </div>

          {resolvedModelUrl && (
            <a
              href={withDownloadName(resolvedModelUrl, displayName)}
              download={displayName}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-border/80 bg-background/60 hover:bg-muted text-xs font-medium text-foreground transition-all shadow-sm"
              title="Download original 3D model file"
            >
              <Download className="h-3.5 w-3.5 text-muted-foreground" />
              Download STL
            </a>
          )}
        </div>
      </div>

      {/* Expiry Alerts */}
      {status === 'sent' && !isExpired && daysRemaining !== null && daysRemaining <= 7 && (
        <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/20 flex items-center gap-3">
          <Clock className="h-5 w-5 text-amber-700 dark:text-amber-500 shrink-0" />
          <div>
            <p className="text-sm font-semibold text-amber-800 dark:text-amber-500">Quote expires soon</p>
            <p className="text-xs text-amber-900 dark:text-amber-500/80 mt-0.5">
              This quote is valid for {daysRemaining} more day{daysRemaining !== 1 ? 's' : ''}. Complete verification and approval to lock in this pricing.
            </p>
          </div>
        </div>
      )}

      {isExpired && (
        <div className="p-4 rounded-xl bg-destructive/10 border border-destructive/20 flex items-center gap-3">
          <XCircle className="h-5 w-5 text-destructive shrink-0" />
          <div>
            <p className="text-sm font-semibold text-destructive">Quote has expired</p>
            <p className="text-xs text-destructive/80 mt-0.5">
              Please contact our engineering team to refresh pricing and lead times.
            </p>
          </div>
        </div>
      )}

      {/* Main Grid: 3D Preview & Specs on Left, Quote Summary on Right */}
      <div className="grid gap-6 lg:grid-cols-3">
        {/* Left Column (2 Cols) */}
        <div className="lg:col-span-2 space-y-6">
          {/* 3D Model Viewer Card */}
          <div className="card-industrial overflow-hidden border border-border/80 shadow-md">
            <div className="p-3.5 sm:p-4 border-b border-border flex items-center justify-between bg-card/60">
              <div className="flex items-center gap-2">
                <Box className="h-4 w-4 text-primary" />
                <span className="text-sm font-semibold text-foreground">Interactive 3D Model Preview</span>
                <span className="text-[10px] font-mono uppercase px-1.5 py-0.5 rounded bg-primary/10 text-primary border border-primary/20">
                  STL
                </span>
              </div>
              <span className="text-[11px] text-muted-foreground hidden sm:inline-flex items-center gap-1">
                Drag to rotate · Scroll to zoom
              </span>
            </div>

            {/* One tab per part: the preview, metrics and specs below follow it. */}
            {isMultiFile && (
              <div className="flex flex-wrap gap-2 p-3 border-b border-border bg-card/40" role="tablist" aria-label="Parts in this quote">
                {quoteGroup.items.map((item, i) => (
                  <button
                    key={item.id}
                    type="button"
                    role="tab"
                    aria-selected={item.id === quote.id}
                    data-testid={`quote-part-tab-${i}`}
                    onClick={() => setSelectedIndex(i)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-mono border transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary ${
                      item.id === quote.id
                        ? 'bg-primary/10 border-primary/40 text-primary font-semibold'
                        : 'bg-background/50 border-border/60 text-muted-foreground hover:text-foreground'
                    }`}
                  >
                    {i + 1}. {partName(item)}
                  </button>
                ))}
              </div>
            )}

            {/* Viewport */}
            <div className="relative h-[380px] w-full bg-black/40 overflow-hidden">
              {resolvedModelUrl ? (
                <Suspense
                  fallback={
                    <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 text-muted-foreground bg-background/50">
                      <Loader2 className="h-8 w-8 animate-spin text-primary" />
                      <span className="text-xs">Loading 3D mesh...</span>
                    </div>
                  }
                >
                  <ModelViewer
                    key={quote.id}
                    className="w-full h-full"
                    fileUrl={resolvedModelUrl}
                    fileName={partName(quote)}
                    rotationDeg={quote.rotationDeg}
                  />
                </Suspense>
              ) : (
                <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 text-muted-foreground p-6 text-center">
                  <div className="h-12 w-12 rounded-xl bg-muted flex items-center justify-center">
                    <Package className="h-6 w-6 text-muted-foreground" />
                  </div>
                  <p className="text-sm font-medium text-foreground">No 3D file attached to this quote</p>
                  <p className="text-xs text-muted-foreground max-w-sm">
                    The 3D model for this quote can't be previewed here.
                  </p>
                </div>
              )}
            </div>

            {/* Quick Metrics Under 3D Viewer */}
            <div className="p-3 bg-card/80 border-t border-border/60 grid grid-cols-2 sm:grid-cols-4 gap-2 text-center text-xs">
              <div className="p-2 rounded-lg bg-background/50 border border-border/40">
                <span className="text-[10px] text-muted-foreground uppercase tracking-wider block font-medium">
                  Dimensions
                </span>
                <span className="font-mono text-foreground font-semibold text-xs mt-0.5 block truncate">
                  {formatDimensions(quote.dimensions)}
                </span>
              </div>
              <div className="p-2 rounded-lg bg-background/50 border border-border/40">
                <span className="text-[10px] text-muted-foreground uppercase tracking-wider block font-medium">
                  Part Volume
                </span>
                <span className="font-mono text-foreground font-semibold text-xs mt-0.5 block truncate">
                  {formatVolume(quote.volumeMm3)}
                </span>
              </div>
              <div className="p-2 rounded-lg bg-background/50 border border-border/40">
                <span className="text-[10px] text-muted-foreground uppercase tracking-wider block font-medium">
                  Est. Print Time
                </span>
                <span className="font-mono text-foreground font-semibold text-xs mt-0.5 block truncate">
                  {formatPrintTime(quote.printTimeSeconds)}
                </span>
              </div>
              <div className="p-2 rounded-lg bg-background/50 border border-border/40">
                <span className="text-[10px] text-muted-foreground uppercase tracking-wider block font-medium">
                  Est. Weight
                </span>
                <span className="font-mono text-foreground font-semibold text-xs mt-0.5 block truncate">
                  {quote.filamentGrams ? `${quote.filamentGrams.toFixed(1)} g` : '—'}
                </span>
              </div>
            </div>
          </div>

          {/* Manufacturing Specifications Card */}
          <div className="card-industrial overflow-hidden border border-border/80 shadow-md">
            <div className="p-3.5 sm:p-4 border-b border-border flex items-center justify-between bg-card/60">
              <div className="flex items-center gap-2">
                <Sliders className="h-4 w-4 text-primary" />
                <h2 className="text-sm font-semibold text-foreground">Manufacturing Specifications</h2>
              </div>
              <span className="text-xs text-muted-foreground font-mono">
                Qty: {quote.quantity}
              </span>
            </div>

            <div className="p-4 sm:p-5 grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-4">
              {/* Process */}
              <div className="p-3 rounded-xl bg-muted/40 border border-border/60">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground block">
                  Technology / Process
                </span>
                <div className="mt-1 flex items-center gap-1.5">
                  <span className="font-semibold text-sm text-foreground">
                    {quote.process?.name || 'FDM (Fused Deposition Modeling)'}
                  </span>
                </div>
              </div>

              {/* Material */}
              <div className="p-3 rounded-xl bg-muted/40 border border-border/60">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground block">
                  Material
                </span>
                <div className="mt-1 flex items-center gap-1.5">
                  <span className="font-semibold text-sm text-foreground">
                    {quote.material?.name || 'PLA'}
                  </span>
                </div>
              </div>

              {/* Color */}
              <div className="p-3 rounded-xl bg-muted/40 border border-border/60">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground block">
                  Color
                </span>
                <div className="mt-1 flex items-center gap-2">
                  <span
                    className="h-3 w-3 rounded-full border border-border/60 shadow-sm shrink-0"
                    style={{
                      backgroundColor:
                        quote.color?.toLowerCase() === 'white'
                          ? '#ffffff'
                          : quote.color?.toLowerCase() === 'black'
                          ? '#18181b'
                          : quote.color?.toLowerCase() === 'red'
                          ? '#ef4444'
                          : quote.color?.toLowerCase() === 'blue'
                          ? '#3b82f6'
                          : quote.color?.toLowerCase() === 'grey' || quote.color?.toLowerCase() === 'gray'
                          ? '#6b7280'
                          : '#e2e8f0',
                    }}
                  />
                  <span className="font-semibold text-sm text-foreground">
                    {quote.color || 'Standard'}
                  </span>
                </div>
              </div>

              {/* Infill */}
              <div className="p-3 rounded-xl bg-muted/40 border border-border/60">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground block">
                  Infill
                </span>
                <div className="mt-1 flex items-center gap-1.5">
                  <span className="font-semibold text-sm text-foreground font-mono">
                    {quote.infillLabel || (quote.infillPercent ? `${quote.infillPercent}% Infill` : '20% Infill')}
                  </span>
                </div>
              </div>

              {/* Layer Resolution */}
              <div className="p-3 rounded-xl bg-muted/40 border border-border/60">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground block">
                  Layer height
                </span>
                <div className="mt-1 flex items-center gap-1.5">
                  <span className="font-semibold text-sm text-foreground font-mono">
                    {quote.precisionLabel || (quote.layers ? `${quote.layers} layers` : '0.20mm (Standard)')}
                  </span>
                </div>
              </div>

              {/* Support */}
              <div className="p-3 rounded-xl bg-muted/40 border border-border/60">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground block">
                  Support Structure
                </span>
                <div className="mt-1 flex items-center gap-1.5">
                  <span className="font-semibold text-sm text-foreground capitalize">
                    {quote.supportType && quote.supportType !== 'none'
                      ? `${quote.supportType}${quote.supportDensity ? ` (${quote.supportDensity}%)` : ''}`
                      : 'None'}
                  </span>
                </div>
              </div>

              {/* Dimensions */}
              <div className="p-3 rounded-xl bg-muted/40 border border-border/60">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground block">
                  Bounding Box (X × Y × Z)
                </span>
                <div className="mt-1 flex items-center gap-1.5">
                  <span className="font-semibold text-sm text-foreground font-mono">
                    {formatDimensions(quote.dimensions)}
                  </span>
                </div>
              </div>

              {/* Volume */}
              <div className="p-3 rounded-xl bg-muted/40 border border-border/60">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground block">
                  Part Volume
                </span>
                <div className="mt-1 flex items-center gap-1.5">
                  <span className="font-semibold text-sm text-foreground font-mono">
                    {formatVolume(quote.volumeMm3)}
                  </span>
                </div>
              </div>

              {/* Unit Price */}
              <div className="p-3 rounded-xl bg-muted/40 border border-border/60">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground block">
                  Unit Price
                </span>
                <div className="mt-1 flex items-center gap-1.5">
                  <span className="font-semibold text-sm text-foreground font-mono text-primary">
                    {formatINR(quote.calculatedPrice, false)}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Right Column (Sticky Quote Summary & Payment Actions) */}
        <div className="space-y-4">
          <div className="card-industrial p-5 space-y-5 sticky top-6 border border-border/80 shadow-md">
            <div>
              <h2 className="font-semibold text-foreground text-base">Quote Summary</h2>
              <p className="text-xs text-muted-foreground mt-0.5">
                Review pricing and confirm your order
              </p>
            </div>

            {/* Line Item preview */}
            <div className="space-y-2 max-h-60 overflow-y-auto pr-1 custom-scrollbar">
              {quoteGroup.items.map((item, i) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setSelectedIndex(i)}
                  aria-pressed={item.id === quote.id}
                  title="Show this part in the preview"
                  className={`w-full text-left p-3 rounded-xl border flex items-center justify-between transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary ${
                    isMultiFile && item.id === quote.id ? 'bg-primary/5 border-primary/30' : 'bg-muted/30 border-border/50 hover:bg-muted/50'
                  }`}
                >
                  <div className="min-w-0 flex-1 pr-2">
                    <p className="text-xs font-semibold text-foreground truncate font-mono">
                      {partName(item)}
                    </p>
                    <p className="text-[11px] text-muted-foreground mt-0.5">
                      {item.material?.name || 'PLA'} · {item.color || 'White'}
                    </p>
                    {item.pricedByHand && (
                      <p className="text-[10px] text-muted-foreground mt-0.5">Priced by our engineers</p>
                    )}
                  </div>
                  <div className="text-right shrink-0">
                    <span className="text-xs font-mono font-semibold text-foreground block">
                      {formatINR((item.calculatedPrice * item.quantity), false)}
                    </span>
                    <span className="text-[10px] text-muted-foreground font-mono">
                      {formatINR(item.calculatedPrice, false)} × {item.quantity}
                    </span>
                  </div>
                </button>
              ))}
            </div>

            {/* Parts this quote leaves out of the order, and why. */}
            {excludedParts.length > 0 && (
              <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-3 space-y-1.5" data-testid="quote-excluded-parts">
                <p className="text-xs font-semibold text-foreground">Not included in this quote</p>
                {excludedParts.map((p, i) => (
                  <p key={i} className="text-[11px] text-muted-foreground">
                    <span className="font-medium text-foreground">{p.fileName || 'A part'}</span>: {p.reason}
                  </p>
                ))}
                <p className="text-[10px] text-muted-foreground">Accepting this quote removes them from your order.</p>
              </div>
            )}

            {/* Financial Breakdown */}
            <div className="space-y-2.5 text-sm pt-1">
              <div className="flex justify-between">
                <span className="text-muted-foreground text-xs">
                  {hasBreakdownExtras ? 'Parts Subtotal' : 'Subtotal'}
                </span>
                <span className="font-mono text-xs text-foreground font-medium">
                  {formatINR(partsSubtotal, false)}
                </span>
              </div>
              {customLineItems.length > 0 && (
                <div className="space-y-1.5 border-t border-border/50 pt-2">
                  <div className="flex justify-between">
                    <span className="text-muted-foreground text-xs font-medium">Additional Services</span>
                    <span className="font-mono text-xs text-foreground font-medium">
                      {formatINR(customServicesSubtotal, false)}
                    </span>
                  </div>
                  {customLineItems.map((c, idx) => (
                    <div key={c.id || idx} className="flex justify-between text-[11px] text-muted-foreground pl-2">
                      <span className="truncate pr-2">
                        {c.description}
                        {c.quantity > 1 ? ` ×${c.quantity}` : ''}
                      </span>
                      <span className="font-mono shrink-0">{formatINR((c.totalPrice || 0), false)}</span>
                    </div>
                  ))}
                </div>
              )}
              {discountAmount > 0 && (
                <div className="flex justify-between text-emerald-600 dark:text-emerald-400">
                  <span className="text-xs">
                    Discount ({discountPercent}%{quoteGroup.discountReason ? ` — ${quoteGroup.discountReason}` : ''})
                  </span>
                  <span className="font-mono text-xs font-medium">
                    -{formatINR(discountAmount, false)}
                  </span>
                </div>
              )}
              <div className="flex justify-between">
                <span className="text-muted-foreground text-xs">GST (18%)</span>
                <span className="font-mono text-xs text-foreground font-medium">
                  {formatINR(quoteGroup.taxAmount, false)}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground text-xs">
                  {chooseDelivery ? 'Courier delivery' : 'Delivery'}
                </span>
                <span className="font-mono text-xs text-foreground font-medium" data-testid="quote-shipping">
                  {formatINR(quoteGroup.shippingPrice, false)}
                </span>
              </div>
            </div>

            <div className="pt-3.5 border-t border-border space-y-1">
              <div className="flex justify-between items-baseline">
                <span className="font-semibold text-sm text-foreground">
                  {chooseDelivery ? 'Total, delivered' : 'Total (Incl. Taxes)'}
                </span>
                <span className="font-mono font-bold text-2xl text-foreground tracking-tight" data-testid="quote-total">
                  {formatINR(total, false)}
                </span>
              </div>
              {chooseDelivery && (
                <p className="text-xs text-muted-foreground text-right" data-testid="quote-pickup-total">
                  or {formatINR(pickupTotal, false)} if you collect it from us
                </p>
              )}
            </div>

            {quote.expiresAt && (
              <div className="flex items-center gap-1.5 text-xs text-muted-foreground pt-1">
                <Calendar className="h-3.5 w-3.5 text-muted-foreground" />
                <span>Valid until {formatDate(quote.expiresAt)}</span>
              </div>
            )}

            {/* Action Buttons */}
            {status === 'sent' && !isExpired && (
              <div className="space-y-2 pt-2">
                <button
                  onClick={() => (chooseDelivery ? setAcceptOpen(true) : updateStatus('accepted'))}
                  disabled={acting}
                  className="w-full btn-primary py-2.5 flex items-center justify-center gap-2 font-medium"
                >
                  {acting ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle className="h-4 w-4" />}
                  Accept quote
                </button>
                <button
                  onClick={() => setRejectOpen(true)}
                  disabled={acting}
                  className="w-full btn-secondary py-2 flex items-center justify-center gap-2 text-xs text-muted-foreground hover:text-destructive transition-colors"
                >
                  <XCircle className="h-3.5 w-3.5" />
                  Decline quote
                </button>
              </div>
            )}

            <AcceptQuoteDialog
              open={acceptOpen}
              onOpenChange={setAcceptOpen}
              shipping={quoteGroup.shippingPrice}
              pickupTotal={pickupTotal}
              deliveredTotal={total}
              savedAddress={savedAddress || undefined}
              submitting={acting}
              onConfirm={(delivery) => updateStatus('accepted', { delivery })}
            />

            <Dialog open={rejectOpen} onOpenChange={setRejectOpen}>
              <DialogContent>
                <DialogHeader>
                  <DialogTitle>Decline this quote?</DialogTitle>
                  <DialogDescription>
                    Tell us why, so we can send a better quote if possible. Nothing is charged.
                  </DialogDescription>
                </DialogHeader>
                <RadioGroup value={rejectCode} onValueChange={setRejectCode} aria-label="Reason">
                  {REJECTION_REASONS.map((r) => (
                    <div key={r.code} className="flex items-center gap-2">
                      <RadioGroupItem id={`reject-${r.code}`} value={r.code} />
                      <Label htmlFor={`reject-${r.code}`}>{r.label}</Label>
                    </div>
                  ))}
                </RadioGroup>
                <Textarea
                  value={rejectText}
                  onChange={(e) => setRejectText(e.target.value)}
                  maxLength={1000}
                  placeholder={rejectCode === 'other' ? 'Tell us briefly why (required)' : 'Anything else we should know? (optional)'}
                  aria-label="Details"
                />
                <DialogFooter>
                  <button type="button" className="btn-secondary px-4 py-2 text-sm" onClick={() => setRejectOpen(false)}>
                    Keep quote
                  </button>
                  <button
                    type="button"
                    className="btn-primary px-4 py-2 text-sm"
                    disabled={acting || !rejectCode || (rejectCode === 'other' && !rejectText.trim())}
                    onClick={async () => {
                      await updateStatus('rejected', { reasonCode: rejectCode, reason: rejectText.trim() || undefined });
                      setRejectOpen(false);
                    }}
                  >
                    Decline quote
                  </button>
                </DialogFooter>
              </DialogContent>
            </Dialog>

            {status === 'accepted' && quote.order && PAID_ORDER_STATUSES.has(quote.order.status) && (
              <div className="p-3.5 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-center">
                <CheckCircle className="h-6 w-6 text-emerald-700 dark:text-emerald-500 mx-auto mb-1.5" />
                <p className="text-sm font-semibold text-emerald-800 dark:text-emerald-400">{quote.order.status === 'paid' ? 'Payment received' : 'Order confirmed'}</p>
                <p className="text-xs text-emerald-900 dark:text-emerald-400/80 mt-1">
                  Order <span className="font-mono font-semibold">{quote.order.orderNumber}</span>{quote.order.status === 'paid' ? ' is paid' : ' is confirmed'}. We'll update its status here as it goes into production.
                </p>
              </div>
            )}

            {/* Pay only while payment is due: after it, the order moves on to
                confirmed / in production and must never ask again. */}
            {status === 'accepted' && quote.order?.id && PAYABLE_ORDER_STATUSES.has(quote.order.status) && !onlinePayments && (
              <div className="p-3.5 rounded-xl bg-emerald-500/10 border border-emerald-500/20" data-testid="quote-offline-payment">
                <p className="text-sm font-semibold text-emerald-800 dark:text-emerald-400">Quote accepted</p>
                <p className="text-xs text-emerald-900 dark:text-emerald-400/80 mt-1">
                  Order <span className="font-mono font-semibold">{quote.order.orderNumber}</span>, {formatINR(total, false)}. {OFFLINE_PAYMENT_NOTE}
                </p>
              </div>
            )}

            {status === 'accepted' && quote.order?.id && PAYABLE_ORDER_STATUSES.has(quote.order.status) && onlinePayments && (
              <div className="space-y-2.5 pt-1">
                <button
                  onClick={payForOrder}
                  disabled={paying}
                  className="w-full btn-primary py-3 flex items-center justify-center gap-2 text-base font-semibold shadow-lg shadow-primary/20 hover:shadow-primary/30 transition-all"
                >
                  {paying ? <Loader2 className="h-5 w-5 animate-spin" /> : <CreditCard className="h-5 w-5" />}
                  Pay {formatINR(total, false)}
                </button>
                <p className="text-[11px] text-muted-foreground text-center">
                  Order <span className="font-mono font-medium">{quote.order.orderNumber}</span> — payment required to start production
                </p>
              </div>
            )}

            {status === 'accepted' && !quote.order?.id && (
              <div className="p-3.5 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-center">
                <CheckCircle className="h-6 w-6 text-emerald-700 dark:text-emerald-500 mx-auto mb-1.5" />
                <p className="text-sm font-semibold text-emerald-800 dark:text-emerald-400">Quote accepted</p>
                <p className="text-xs text-emerald-900 dark:text-emerald-400/80 mt-1">Our team will be in touch about the next steps.</p>
              </div>
            )}

            {status === 'rejected' && (
              <div className="p-3.5 rounded-xl bg-muted/60 border border-border text-center">
                <XCircle className="h-6 w-6 text-muted-foreground mx-auto mb-1.5" />
                <p className="text-sm font-semibold text-muted-foreground">Quote declined</p>
                <p className="text-xs text-muted-foreground mt-1">You can request a new quote at any time.</p>
              </div>
            )}
          </div>

          <div className="card-industrial p-4 border border-border/80">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-1.5">
              Need Assistance?
            </h3>
            <p className="text-xs text-muted-foreground leading-relaxed">
              Have questions regarding tolerance, material properties, or lead times? Contact our engineering team.
            </p>
            <a
              href={`mailto:${CONTACT_EMAIL}`}
              className="text-xs font-medium text-primary hover:underline mt-2.5 inline-block"
            >
              {CONTACT_EMAIL}
            </a>
          </div>
        </div>
      </div>
    </div>
  );
}

