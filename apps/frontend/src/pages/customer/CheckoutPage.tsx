import { useEffect, useState, useMemo, lazy, Suspense } from 'react';
import { useReviewBeforePayment } from '@/lib/checkoutMode';
import { projectDisplayName } from '@/lib/projectName';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useProjectStore } from '@/store/projectStore';
import { useCustomerAuthStore } from '@/store/authStore';
import { useCheckoutFormStore } from '@/store/checkoutFormStore';
import { toast } from '@/hooks/use-toast';
import { useAllReferenceData } from '@/hooks/useReferenceData';
import type { CustomerInfo, DeliveryInfo, PaymentInfo } from '@/types/customer';
import { CreditCard,
  ArrowRight,
  ArrowLeft,
  Truck,
  Package,
  Clock,
  Zap,
  Building2,
  Check,
  AlertCircle,
  Trash2,
  Eye,
  EyeOff,
  Loader2,
} from 'lucide-react';
import { uploadFiles, getAuthHeaders, extractErrorMessage } from '@/lib/api';
import axios from 'axios';
import { cn } from '@/lib/utils';
import { GST_RATE } from '@/lib/money';
import { ModelThumbnail } from '@/components/parts/ModelThumbnail';
import { getCleanModelUrl, LocalFileCache } from '@/lib/blobRegistry';
import { addGuestOrderId } from '@/lib/guestOrders';
import { openRazorpayCheckout, pollForOrderPaid } from '@/lib/razorpay';
import {
  Dialog,
  DialogContent,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog';
import { Checkbox } from '@/components/ui/checkbox';
import { ToastAction } from '@/components/ui/toast';

// Lazy — ModelViewer pulls in three.js/@react-three/fiber/@react-three/drei,
// and this is the public checkout route. Only mounted inside the 3D-preview
// dialog below (opened on demand), so deferring the import keeps three.js
// out of /checkout's initial chunk.
const ModelViewer = lazy(() =>
  import('@/components/quote/ModelViewer').then((m) => ({ default: m.ModelViewer }))
);

const inputShellClass =
  'w-full rounded-xl border border-border/70 bg-background/70 px-4 py-3 text-sm text-foreground placeholder:text-muted-foreground/60 shadow-sm transition-all focus:border-primary focus:bg-background focus:ring-0';

const labelClass = 'text-[11px] font-semibold uppercase tracking-[0.2em] text-muted-foreground';

const deliveryOptions = [
  {
    method: 'pickup' as const,
    label: 'Pickup',
    description: 'Collect it from our workshop',
    days: 3,
    icon: Building2,
  },
  {
    method: 'courier' as const,
    label: 'Standard Courier',
    description: '',
    days: 7,
    icon: Truck,
  },
];

const paymentOptions = [
  { method: 'card' as const, label: 'Card', description: 'Pay by debit/credit card' },
  { method: 'upi' as const, label: 'UPI', description: 'Pay via UPI' },
  { method: 'bank_transfer' as const, label: 'Bank Transfer', description: 'Pay via NEFT/RTGS' },
  { method: 'pay_later' as const, label: 'Pay Later', description: 'Invoice on delivery' },
];

// card/upi go through Razorpay (Checkout.js, loaded via a <script> tag in
// index.html -- not an npm package, avoids load-order races with the
// widget's global constructor). Test-mode only for now, per TEAM-TASKS.md.
const GATEWAY_PAYMENT_METHODS = new Set<PaymentInfo['method']>(['card', 'upi']);

interface FormErrors {
  fullName?: string;
  email?: string;
  phone?: string;
  addressLine1?: string;
  city?: string;
  state?: string;
  postalCode?: string;
  password?: string;
}

// Client-side only -- catches obvious typos before a round trip, never
// trusted as the real check. A password field here creates an OPTIONAL
// customer account at checkout time (see the "create a password" checkbox
// below); this is not meant to be an elaborate policy, just a sane floor.
const PASSWORD_MIN_LENGTH = 8;

// Client-side regex pattern validators for email, phone, pincode
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const PHONE_PATTERN = /^(?:\+91[\-\s]?)?[6-9]\d{9}$/; // Indian mobile: 10 digits, starts 6-9, optional +91
const PINCODE_PATTERN = /^[1-9][0-9]{5}$/; // Indian PIN code: 6 digits, can't start with 0

interface CheckoutDisplayItem {
  id: string;
  name: string;
  quantity: number;
  material: string;
  color: string;
  totalPrice: number;
  /** Why our engineers review this part; its price comes in their quote. */
  reviewReason?: string | null;
  fileUrl?: string;
  fileId?: string;
  configFileUrl?: string;
  cartFileUrl?: string;
  liveFileUrl?: string;
  rawFile?: File;
}

// Component that resolves 3D model URL asynchronously with multiple
// fallbacks. Deliberately a MODULE-SCOPE component (not nested inside
// CheckoutPage) -- it used to be defined inside CheckoutPage's render
// body, which made it a brand-new component type on every render, so
// every keystroke in the checkout form (name/address/etc.) unmounted and
// remounted every item thumbnail: re-resolving blob URLs/IndexedDB reads
// and tearing down + reinitializing each embedded WebGL canvas. As a
// stable top-level reference, React now only re-renders it when its own
// props actually change. Found + fixed 2026-08-20.
function CheckoutItemThumbnail({ item }: { item: CheckoutDisplayItem }) {
  const [resolvedUrl, setResolvedUrl] = useState<string | null>(null);
  const [is3DActive, setIs3DActive] = useState(false);

  useEffect(() => {
    let cancelled = false;
    // Tracks a blob: URL created BY THIS EFFECT RUN specifically (as
    // opposed to one resolved via getCleanModelUrl, which returns a
    // blob URL some other store already owns and is responsible for
    // revoking) -- only ours gets revoked below.
    let ownedBlobUrl: string | null = null;

    // Try sync sources first
    const syncUrl =
      getCleanModelUrl(item.configFileUrl) ||
      getCleanModelUrl(item.liveFileUrl) ||
      getCleanModelUrl(item.cartFileUrl) ||
      null;

    if (syncUrl) {
      setResolvedUrl(syncUrl);
      return () => {
        cancelled = true;
      };
    }

    if (item.rawFile) {
      ownedBlobUrl = URL.createObjectURL(item.rawFile);
      setResolvedUrl(ownedBlobUrl);
      return () => {
        cancelled = true;
        if (ownedBlobUrl) URL.revokeObjectURL(ownedBlobUrl);
      };
    }

    // Async fallback: try IndexedDB LocalFileCache
    if (item.fileId) {
      LocalFileCache.getFile(item.fileId).then((cachedFile) => {
        if (cancelled) return;
        if (cachedFile) {
          const blobUrl = URL.createObjectURL(cachedFile);
          ownedBlobUrl = blobUrl;
          setResolvedUrl(blobUrl);
        }
      }).catch((e) => {
        console.error('[CheckoutItemThumbnail] IndexedDB error:', e);
      });
    }

    return () => {
      cancelled = true;
      // If the promise above already resolved and created a blob URL by
      // the time this cleanup runs, revoke it -- it was created solely
      // for this effect run (this item/fileId), nothing else references it.
      if (ownedBlobUrl) URL.revokeObjectURL(ownedBlobUrl);
    };
  }, [item.configFileUrl, item.liveFileUrl, item.cartFileUrl, item.rawFile, item.fileId]);

  if (resolvedUrl) {
    return (
      <Dialog open={is3DActive} onOpenChange={setIs3DActive}>
        <DialogTrigger asChild>
          <div className="h-full w-full cursor-pointer hover:opacity-80 transition-opacity">
            <ModelThumbnail modelUrl={resolvedUrl} className="h-full w-full" onClick={() => setIs3DActive(true)} />
          </div>
        </DialogTrigger>
        <DialogContent className="max-w-4xl bg-card border-border text-foreground p-0 overflow-hidden rounded-2xl shadow-elevated">
          <div className="grid md:grid-cols-[1.5fr_1fr] h-[85vh] md:h-[600px]">
            {/* Left: 3D Viewer */}
            <div className="relative bg-secondary/10 h-full border-r border-border/50 flex items-center justify-center">
              <Suspense fallback={<Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />}>
                <ModelViewer
                  className="w-full h-full"
                  fileUrl={resolvedUrl}
                  fileName={item.name}
                  onClose={() => setIs3DActive(false)}
                />
              </Suspense>
            </div>

            {/* Right: Info */}
            <div className="p-6 flex flex-col gap-6 overflow-y-auto">
              <div>
                <DialogTitle className="text-xl font-bold mb-2">{item.name}</DialogTitle>
                <div className="flex flex-wrap gap-2 text-xs">
                  <span className="px-2.5 py-1 rounded-md bg-primary/10 text-primary font-medium border border-primary/20">
                    {item.material}
                  </span>
                </div>
              </div>

              <div className="space-y-4">
                <h4 className="text-sm font-bold border-b border-border/50 pb-2 flex items-center gap-2">
                  <Package className="h-4 w-4 text-primary" /> Configuration
                </h4>
                <div className="grid grid-cols-2 gap-4 text-sm bg-secondary/20 p-4 rounded-xl">
                  <div>
                    <span className="text-muted-foreground block text-[11px] uppercase tracking-wider mb-1">Quantity</span>
                    <span className="font-semibold">{item.quantity}x</span>
                  </div>
                  <div>
                    <span className="text-muted-foreground block text-[11px] uppercase tracking-wider mb-1">Color</span>
                    <span className="font-semibold flex items-center gap-1.5">
                      <span className="w-3 h-3 rounded-full inline-block border border-border/60 shadow-sm" style={{ backgroundColor: item.color === 'Black' ? '#222' : item.color === 'White' ? '#fff' : item.color }}></span>
                      {item.color}
                    </span>
                  </div>
                </div>
              </div>

              <div className="mt-auto pt-6 border-t border-border/50">
                <div className="flex justify-between items-center bg-primary/5 p-4 rounded-xl border border-primary/10">
                  <span className="text-sm font-bold text-foreground uppercase tracking-wider">Total Price</span>
                  <span className="text-2xl font-black text-primary">₹{item.totalPrice?.toLocaleString('en-IN', { maximumFractionDigits: 2 })}</span>
                </div>
              </div>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    );
  }

  // If no URL could be resolved (e.g. legacy fetched order without file data),
  // simply return the original cube icon without any interactive wrapper
  return <Package className="h-8 w-8" />;
}

export default function CheckoutPage() {
  // Review before payment: this submits the order to our engineers; the
  // customer pays the quote after accepting it (lib/checkoutMode.ts).
  const reviewBeforePayment = useReviewBeforePayment();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const orderId = searchParams.get('orderId');
  const { cart, getCartTotal, placeOrderWithCheckout, removeFromCart, clearCart, currentJob } = useCustomerJobStore();
  const { infillOptions, precisionOptions } = useAllReferenceData();

  const [fetchedOrder, setFetchedOrder] = useState<any>(null);
  const [isFetchingOrder, setIsFetchingOrder] = useState(false);

  // Lifted into a persisted store (checkoutFormStore.ts) so navigating away
  // from /checkout and back -- e.g. to double-check something on the home
  // page -- doesn't wipe what the customer already typed (issue #159).
  // Plain useState here would be cleared on every unmount, which is
  // exactly what happens on any navigation away from this page.
  const {
    customer, delivery, payment, notes, createAccount,
    setCustomer, setDelivery, setPayment, setNotes, setCreateAccount,
    populateFromUser,
    reset: resetCheckoutForm,
  } = useCheckoutFormStore();

  const [errors, setErrors] = useState<FormErrors>({});
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [courierEstimate, setCourierEstimate] = useState<{
    deliveryCost: number;
    deliveryCostPaise: number;
    estimatedDays: number;
  } | null>(null);
  const [isEstimatingShipping, setIsEstimatingShipping] = useState(false);
  const [shippingEstimateError, setShippingEstimateError] = useState<string | null>(null);
  const [estimateRetryNonce, setEstimateRetryNonce] = useState(0);
  const [showCourierQuoteNotice, setShowCourierQuoteNotice] = useState(false);

  const handleDeliveryMethodChange = (method: DeliveryInfo['method']) => {
    setDelivery({ ...delivery, method });
    if (method === 'courier' && delivery.method !== 'courier') {
      setShowCourierQuoteNotice(true);
    }
  };

  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const user = useCustomerAuthStore((s) => s.user);
  const isCustomerLoggedIn = useCustomerAuthStore((s) => s.isAuthenticated);

  // Auto-populate customer details if logged in
  useEffect(() => {
    if (user) {
      populateFromUser(user);
    }
  }, [user, populateFromUser]);

  const isFormValid = useMemo(() => {
    if (!customer.fullName.trim()) return false;
    if (!customer.email.trim() || !EMAIL_PATTERN.test(customer.email.trim())) return false;
    if (!customer.phone.trim() || !PHONE_PATTERN.test(customer.phone.trim().replace(/[\s\-]/g, ''))) return false;
    if (delivery.method === 'courier') {
      if (!delivery.address?.line1?.trim()) return false;
      if (!delivery.address?.city?.trim()) return false;
      if (!delivery.address?.state?.trim()) return false;
      if (!delivery.address?.postalCode?.trim() || !PINCODE_PATTERN.test(delivery.address.postalCode.trim())) return false;
    }
    if (createAccount) {
      if (!password.trim() || password.length < PASSWORD_MIN_LENGTH) return false;
    }
    return true;
  }, [customer, delivery, createAccount, password]);

  useEffect(() => {
    // Only redirect home if no orderId AND cart is empty
    if (!orderId && cart.length === 0 && !isSubmitting) {
      navigate('/');
    }
  }, [cart.length, isSubmitting, navigate, orderId]);

  useEffect(() => {
    if (orderId) {
      const fetchOrder = async () => {
        try {
          setIsFetchingOrder(true);
          const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';
          const res = await axios.get(`${BACKEND}/api/customers/orders/${orderId}`, { headers: getAuthHeaders() });
          setFetchedOrder(res.data);
          
          if (!res.data?.masked && res.data?.customer) {
            setCustomer({
              fullName: res.data.customer.name || '',
              company: res.data.customer.company || '',
              email: res.data.customer.email || '',
              phone: res.data.customer.phone || '',
            });
            if (res.data.customer.address) {
              const prevDelivery = useCheckoutFormStore.getState().delivery;
              setDelivery({
                ...prevDelivery,
                address: {
                  ...prevDelivery.address,
                  line1: res.data.customer.address || '',
                  city: res.data.customer.city || '',
                  state: res.data.customer.state || '',
                  postalCode: res.data.customer.pincode || '',
                }
              });
            }
          }
        } catch (err) {
          console.error('Failed to fetch order', err);
          toast({
            title: "Couldn't load this order",
            description: 'Refresh the page to try again.',
            variant: 'destructive',
          });
        } finally {
          setIsFetchingOrder(false);
        }
      };
      fetchOrder();
    }
  }, [orderId]);

  const cartEstimateKey = cart
    .map((i) => `${i.jobItemId}:${i.jobItem.pricing?.quoteLineId ?? ''}:${i.quantity}`)
    .join('|');
  const orderItemsCount = fetchedOrder?.items?.length ?? 0;

  useEffect(() => {
    if (!orderId && cart.length === 0) return;

    // Cart items without a quoteLineId yet cannot be estimated server-side.
    const cartPayload = orderId
      ? []
      : cart
          .filter((i) => Boolean(i.jobItem.pricing?.quoteLineId))
          .map((i) => ({
            quoteLineId: i.jobItem.pricing!.quoteLineId!,
            quantity: i.quantity,
          }));

    if (!orderId && cartPayload.length === 0) {
      setCourierEstimate(null);
      setShippingEstimateError('Unable to calculate courier shipping until all parts are priced.');
      return;
    }

    let cancelled = false;
    const fetchShippingEstimate = async () => {
      try {
        setIsEstimatingShipping(true);
        setShippingEstimateError(null);
        const BACKEND_URL = import.meta.env.VITE_API_URL || (import.meta.env.DEV ? 'http://localhost:8001/api' : '/api');
        const res = await axios.post(
          `${BACKEND_URL}/customers/checkout/shipping-estimate`,
          {
            orderId: orderId || undefined,
            deliveryMethod: 'courier',
            cart: cartPayload,
          },
          { headers: getAuthHeaders() },
        );
        if (cancelled) return;
        const data = res?.data;
        if (data && typeof data.deliveryCost === 'number' && typeof data.deliveryCostPaise === 'number') {
          setCourierEstimate({
            deliveryCost: data.deliveryCost,
            deliveryCostPaise: data.deliveryCostPaise,
            estimatedDays: typeof data.estimatedDays === 'number' ? data.estimatedDays : 7,
          });
        } else {
          setCourierEstimate(null);
          setShippingEstimateError('Could not calculate courier shipping. Please retry.');
        }
      } catch (err: any) {
        if (cancelled) return;
        setCourierEstimate(null);
        setShippingEstimateError(extractErrorMessage(err, 'Could not calculate courier shipping. Please retry.'));
      } finally {
        if (!cancelled) setIsEstimatingShipping(false);
      }
    };

    fetchShippingEstimate();
    return () => {
      cancelled = true;
    };
  }, [orderId, orderItemsCount, cartEstimateKey, estimateRetryNonce]);

  if (!orderId && cart.length === 0) {
    return null;
  }

  const displayItems: CheckoutDisplayItem[] = orderId && fetchedOrder
    ? fetchedOrder.items.map((i: any) => {
        // Get the file URL from the nested jobItem → file relation
        // Try all possible field names from the backend response
        const rawUrl = i.jobItem?.file?.fileUrl 
          || i.jobItem?.file?.url 
          || i.fileUrl 
          || (i.folderPath && i.folderPath.length > 0 ? i.folderPath : null);
        
        // For orders where the backend has no file URL, try to find it from the
        // current in-memory job (which still has rawFile / live blob URLs)
        const liveJobItem = currentJob?.items.find(j => {
          // Match by jobItemId if available
          if (i.jobItemId && j.id === i.jobItemId) return true;
          // Fall back to matching by filename
          const itemName = i.fileName?.replace(/\.[^/.]+$/, '');
          const jobName = j.file.name.replace(/\.[^/.]+$/, '');
          return itemName === jobName;
        });

        const resolvedConfigUrl = rawUrl ? getCleanModelUrl(rawUrl) || rawUrl : undefined;
        const liveUrl = liveJobItem ? (getCleanModelUrl(liveJobItem.file.url) || liveJobItem.config.fileUrl) : undefined;

        return {
          id: i.id,
          name: i.fileName || '3D model file',
          quantity: i.quantity,
          material: i.materialName || i.material || 'Unknown',
          color: i.color || 'White',
          totalPrice: i.totalPrice,
          reviewReason: i.reviewReason || null,
          configFileUrl: resolvedConfigUrl || liveUrl,
          fileId: i.jobItem?.file?.id || liveJobItem?.file.id || i.jobItemId,
          rawFile: liveJobItem?.file.rawFile,
        };
      })
    : cart.map(i => ({
        id: i.jobItemId,
        name: i.jobItem.file.name.replace(/\.[^/.]+$/, ''),
        quantity: i.quantity,
        material: i.jobItem.config.materialId || 'Unknown',
        color: i.jobItem.config.color || 'White',
        totalPrice: i.totalPrice,
        // Pass all possible URL sources for the component to resolve async
        fileId: i.jobItem.file.id,
        configFileUrl: i.jobItem.config.fileUrl,
        cartFileUrl: i.jobItem.file.url,
        liveFileUrl: currentJob?.items.find(j => j.id === i.jobItemId)?.file.url,
        rawFile: currentJob?.items.find(j => j.id === i.jobItemId)?.file.rawFile || i.jobItem.file.rawFile,
      }));

  // Review before payment: flagged and unpriced parts are priced by our
  // engineers, so the summary is an estimate for the ready parts only.
  const isReview = reviewBeforePayment && Boolean(orderId && fetchedOrder);
  const inReview = (item: CheckoutDisplayItem) => isReview && !item.totalPrice;
  const inr = (n: number) => n.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const reviewCount = displayItems.filter(inReview).length;
  const subtotal = isReview
    ? displayItems.filter((i) => !inReview(i)).reduce((s, i) => s + (i.totalPrice || 0), 0)
    : orderId && fetchedOrder ? fetchedOrder.subtotal : getCartTotal();
  const isShippingConfirmed =
    delivery.method === 'pickup' ||
    reviewBeforePayment ||
    (courierEstimate !== null && !isEstimatingShipping && !shippingEstimateError);
  const shippingCost = delivery.method === 'pickup'
    ? 0
    : reviewBeforePayment
      ? 0
      : (courierEstimate?.deliveryCost ?? null);
  const tax = subtotal * GST_RATE;
  const total = shippingCost !== null ? subtotal + shippingCost + tax : null;

  const handleRemoveItem = async (itemId: string, itemName: string) => {
    if (orderId && fetchedOrder) {
      try {
        const BACKEND_URL = import.meta.env.VITE_API_URL || (import.meta.env.DEV ? 'http://localhost:8001/api' : '/api');
        await axios.delete(`${BACKEND_URL}/customers/orders/${orderId}/items/${itemId}`, { headers: getAuthHeaders() });
        toast({
          title: 'Removed from order',
          description: `${itemName} was removed successfully.`,
        });

        // Re-fetch the order to update UI
        setIsFetchingOrder(true);
        const res = await axios.get(`${BACKEND_URL}/customers/orders/${orderId}`, { headers: getAuthHeaders() });
        setFetchedOrder(res.data);
        setIsFetchingOrder(false);
      } catch (error) {
        console.error('Failed to remove item from order:', error);
        // Say why (e.g. the last part can't be removed), not just "failed".
        const detail = axios.isAxiosError(error) && typeof error.response?.data?.detail === 'string'
          ? error.response.data.detail
          : 'Failed to remove item from the order.';
        toast({
          title: 'Could not remove the part',
          description: detail,
          variant: 'destructive',
        });
      }
      return;
    }

    const itemExists = cart.some((item) => item.jobItemId === itemId);

    if (!itemExists) {
      toast({
        title: 'Item not found',
        description: 'This part is no longer in the cart.',
        variant: 'destructive',
      });
      return;
    }

    removeFromCart(itemId);
    toast({
      title: 'Removed from cart',
      description: `${itemName} was removed successfully.`,
    });
  };

  const handleClearCart = () => {
    if (cart.length === 0) {
      toast({
        title: 'Cart already empty',
        description: 'There is nothing left to clear.',
      });
      return;
    }

    clearCart();
    resetCheckoutForm();
    toast({
      title: 'Cart cleared',
      description: 'All items were removed from the cart.',
    });
    navigate('/');
  };



  const validateForm = (): FormErrors => {
    const newErrors: FormErrors = {};

    if (!customer.fullName.trim()) {
      newErrors.fullName = 'Full name is required';
    }

    if (!customer.email.trim()) {
      newErrors.email = 'Email is required';
    } else if (!EMAIL_PATTERN.test(customer.email.trim())) {
      newErrors.email = 'Enter a valid email address';
    }

    if (!customer.phone.trim()) {
      newErrors.phone = 'Phone number is required';
    } else if (!PHONE_PATTERN.test(customer.phone.trim().replace(/[\s\-]/g, ''))) {
      newErrors.phone = 'Enter a valid 10-digit mobile number';
    }

    if (delivery.method === 'courier') {
      if (!delivery.address?.line1.trim()) {
        newErrors.addressLine1 = 'Address is required';
      }
      if (!delivery.address?.city.trim()) {
        newErrors.city = 'City is required';
      }
      if (!delivery.address?.state.trim()) {
        newErrors.state = 'State is required';
      }
      if (!delivery.address?.postalCode.trim()) {
        newErrors.postalCode = 'PIN code is required';
      } else if (!PINCODE_PATTERN.test(delivery.address.postalCode.trim())) {
        newErrors.postalCode = 'Enter a valid 6-digit PIN code';
      }
    }

    if (createAccount) {
      if (!password.trim()) {
        newErrors.password = 'Password is required to create an account';
      } else if (password.length < PASSWORD_MIN_LENGTH) {
        newErrors.password = `Password must be at least ${PASSWORD_MIN_LENGTH} characters`;
      }
    }

    setErrors(newErrors);
    return newErrors;
  };

  // Human-readable labels for the toast summary below -- FormErrors keys
  // aren't presentable as-is (e.g. "addressLine1").
  const FIELD_LABELS: Record<keyof FormErrors, string> = {
    fullName: 'Full name',
    email: 'Email',
    phone: 'Phone number',
    addressLine1: 'Address',
    city: 'City',
    state: 'State',
    postalCode: 'PIN code',
    password: 'Password',
  };



  const handleSubmit = async () => {
    const validationErrors = validateForm();
    const errorKeys = Object.keys(validationErrors) as (keyof FormErrors)[];
    if (errorKeys.length > 0) {
      // Issue #158: a generic "fill in all required fields" toast gave no
      // indication of WHICH field -- name the specific ones now, on top of
      // the inline per-field messages/highlighting added above.
      const missingLabels = errorKeys.map((key) => FIELD_LABELS[key]);
      toast({
        title: errorKeys.length === 1 ? `${missingLabels[0]} needs attention` : 'A few fields need attention',
        description: missingLabels.join(', '),
        variant: 'destructive',
      });
      return;
    }

    if (!isShippingConfirmed) {
      toast({
        title: 'Shipping estimate unavailable',
        description: shippingEstimateError || 'Please wait for the courier shipping estimate to load before placing your order.',
        variant: 'destructive',
      });
      return;
    }

    setIsSubmitting(true);

    try {
      // 1. Gather files from cart
      const filesToUpload: File[] = [];
      console.log("Cart contents during checkout:", cart);
      
      cart.forEach((item) => {
        console.log("Checking item file:", item.jobItem.file);
        if (item.jobItem.file.rawFile && item.jobItem.file.url.startsWith('blob:')) {
          filesToUpload.push(item.jobItem.file.rawFile);
        }
      });
      
      console.log("Files collected to upload (only local blobs):", filesToUpload);

      // 2. Upload if there are any
      const uploadedFileUrls: Record<string, string> = {};
      if (filesToUpload.length > 0) {
        const uploadRes = await uploadFiles(filesToUpload);
        uploadRes.files.forEach(f => {
          uploadedFileUrls[f.original_name] = f.url;
        });
      }

      const { projects, updateProject } = useProjectStore.getState();
      const currentProject = projects.find((p) => p.id === currentJob?.id);
      // The name the customer sees (and staff see), not the stored "Project <n>".
      const activeProjectName = currentProject
        ? projectDisplayName(currentProject.name, currentProject.items.map((i) => i.fileName), currentProject.createdAt || currentProject.savedAt)
        : undefined;
      const checkoutProjectName = activeProjectName || fetchedOrder?.projectName;
      // Use backendId if the project has been synced, otherwise the local id
      const checkoutProjectId = currentProject?.backendId || currentProject?.id || undefined;

      // 3. POST customer details + cart to backend
      const BACKEND_URL = import.meta.env.VITE_API_URL || (import.meta.env.DEV ? 'http://localhost:8001/api' : '/api');
        const checkoutPayload = {
          orderId: orderId || undefined,
          customer,
          delivery,
          payment,
          notes,
          // Optional: only set when the customer opted into "Create a
          // password to track your orders" and actually filled it in.
          // Backend contract (apps/backend/app/api/routes/customer.py,
          // built in parallel): creates an account and returns a JWT
          // when this succeeds, or -- if the email already has an
          // account -- places the order as a guest and returns
          // `accountExists: true` instead of failing. See the response
          // handling right after this call.
          password: createAccount && password ? password : undefined,
          projectName: checkoutProjectName,
          projectId: checkoutProjectId,
          // Backend contract is CheckoutRequest.cart: List[ConfirmOrderItemPayload]
          // (customer.py) -- each entry needs a real quoteLineId, which
          // place_order uses directly (`item.quoteLineId for item in
          // body.cart`) to look up the already-priced QuoteLineItem via
          // create_order_from_quote_lines, the same server-authoritative
          // path confirm_order/the internal quote-accept flow both use.
          // This used to send a much richer object (unitPrice/totalPrice/
          // fileName/materialId/etc, matching an unused CartItemPayload
          // class still sitting in customer.py) that has never matched
          // what the endpoint actually validates against -- every direct
          // cart checkout 422'd on "quoteLineId: Field required" for every
          // item. Found live 2026-09-02. quoteLineId comes from each
          // item's own most recent /pricing/calculate response
          // (item.jobItem.pricing.quoteLineId, set by handlePriceCalculated
          // in CustomerHomePage.tsx) -- guaranteed to exist by the time
          // Confirm is even clickable (gated on a real Calculate result).
          cart: orderId ? [] : cart.map((item) => ({
            quoteLineId: item.jobItem.pricing?.quoteLineId,
            quantity: item.quantity,
          })),
          ...(delivery.method === 'pickup'
            ? { expectedDeliveryCostPaise: 0 }
            : reviewBeforePayment
              ? {}
              : { expectedDeliveryCostPaise: courierEstimate!.deliveryCostPaise }),
        };

        if (!orderId) {
          const missingPriceItem = cart.find((item) => !item.jobItem.pricing?.quoteLineId);
          if (missingPriceItem) {
            toast({
              title: 'A part still needs pricing',
              description: `"${missingPriceItem.jobItem.file.name}" hasn't been priced yet. Go back and click Calculate for it before checking out.`,
              variant: 'destructive',
            });
            setIsSubmitting(false);
            return;
          }
        }

      // Same missing-auth-header bug as CustomerHomePage.tsx's confirm-order
      // call (getAuthHeaders() is already used correctly elsewhere in this
      // same file — GET/DELETE order calls above — just missed here). An
      // order created with a real userId (confirm_order, logged-in
      // customer) requires that same user authenticated to complete
      // checkout on it; with no Authorization header this always 401'd
      // regardless of whether the browser was actually logged in. Found
      // live 2026-08-11.
      const { data: apiOrder } = await axios.post(
        `${BACKEND_URL}/customers/checkout`,
        checkoutPayload,
        { headers: getAuthHeaders() },
      );
      console.log('Order saved to backend:', apiOrder);
      // customer.py's checkout response returns "orderId", never "id" — this
      // read the wrong field, so addGuestOrderId's own !orderId guard
      // silently no-op'd on every real checkout. The order placed fine
      // server-side (the "Order Placed!" toast below reads orderNumber,
      // which WAS correct, masking this), it just never got remembered in
      // this browser's localStorage, so it could never show up in a guest's
      // own "My orders" list. Found live 2026-08-12.
      if (apiOrder?.orderId) addGuestOrderId(apiOrder.orderId);

      // If we asked to create an account and the backend actually did
      // (not the accountExists branch below), log the customer in
      // immediately with the JWT the checkout response carries -- same
      // storage mechanism as RegisterPage.tsx (setCredentials(token, user)).
      if (createAccount && !apiOrder?.accountExists && apiOrder?.access_token && apiOrder?.user) {
        useCustomerAuthStore.getState().setCredentials(apiOrder.access_token, apiOrder.user);
      }

      // 3.5. card/upi -- open Razorpay's Checkout.js widget and wait for
      // the webhook (via polling) to actually confirm payment before
      // treating this as a successful order. bank_transfer/pay_later
      // skip this entirely and keep working exactly as before.
      if (GATEWAY_PAYMENT_METHODS.has(payment.method) && apiOrder?.orderId) {
        try {
          const { data: intent } = await axios.post(
            `${BACKEND_URL}/orders/${apiOrder.orderId}/payment-intent`,
            {},
            { headers: getAuthHeaders() },
          );

          await openRazorpayCheckout(intent, {
            name: customer.fullName,
            email: customer.email,
            contact: customer.phone,
          });

          const confirmed = await pollForOrderPaid(apiOrder.orderId, BACKEND_URL);
          if (!confirmed) {
            toast({
              title: 'Payment received — confirming',
              description: "We're confirming your payment with the bank. You'll get an email shortly; you can also check Order status on your Orders page.",
            });
          }
        } catch (paymentErr: any) {
          toast({
            title: 'Payment not completed',
            description: paymentErr?.message === 'Payment cancelled'
              ? 'Your order was created but payment was cancelled. You can retry payment from your Orders page.'
              : 'Your order was created but payment did not complete. You can retry payment from your Orders page.',
            variant: 'destructive',
          });
          useProjectStore.getState().setActiveSessionProject(null);
          useCustomerJobStore.getState().clearJob();
          navigate('/orders');
          setIsSubmitting(false);
          return;
        }
      }

      // 4. Update local project status to 'ordered' immediately for instant UI feedback
      const projectToMark = currentProject || useProjectStore.getState().projects.find((p) =>
        (checkoutProjectId && (p.id === checkoutProjectId || p.backendId === checkoutProjectId)) ||
        (checkoutProjectName && p.name === checkoutProjectName) ||
        (useProjectStore.getState().activeSessionProjectId && p.id === useProjectStore.getState().activeSessionProjectId) ||
        (currentJob?.id && p.id === currentJob.id)
      );
      if (projectToMark?.id) {
        // The server moved the ordered parts out of the project: it is now
        // 'ordered' (shown under My Orders) only if nothing is left, and parts
        // with our engineers stay in it. Take that state from the server; mark
        // it locally only if it was never synced.
        const refreshed = await useProjectStore.getState()
          .fetchProjectFromBackend(projectToMark.id)
          .catch(() => null);
        if (!refreshed) useProjectStore.getState().markProjectOrdered(projectToMark.id);
      }

      // Clear active session project and current job state so returning to instant quote page starts fresh
      useProjectStore.getState().setActiveSessionProject(null);
      useCustomerJobStore.getState().clearJob();

      // 5. Place order in local store (for UI / order detail page)
      const order = placeOrderWithCheckout({
        customer,
        delivery,
        payment,
        notes,
      }, delivery.method === 'courier' ? (courierEstimate?.deliveryCost ?? 0) : 0);

      // The order already went through server-side by this point -- clear
      // the persisted draft so the next, unrelated checkout doesn't open
      // pre-filled with this order's name/email/phone/address.
      resetCheckoutForm();

      if (order || orderId) {
        const orderNumberText = apiOrder.orderNumber || (order && order.orderNumber) || '';
        if (apiOrder?.accountExists) {
          // Email already belongs to an existing account -- the order
          // still went through as a guest (no account created). Toaster
          // is mounted at the App root (App.tsx) and toasts persist for
          // ~1000s (hooks/use-toast.ts), so this survives the navigate()
          // below rather than disappearing with the page.
          toast({
            title: 'Order placed',
            description: `Your order ${orderNumberText} has been placed successfully. You already have an account with this email — log in to see all your orders.`,
            action: (
              <ToastAction altText="Log in" onClick={() => navigate('/login')}>
                Log in
              </ToastAction>
            ),
          });
        } else {
          toast({
            title: reviewBeforePayment ? 'Submitted for review' : 'Order placed',
            description: reviewBeforePayment
              ? `Order ${orderNumberText} is being reviewed. Your quote will appear in My quotes, usually within 1 business day.`
              : `Your order ${orderNumberText} has been placed successfully`,
          });
        }
        if (orderId) clearCart();
        navigate('/orders');
        return;
      }


      toast({
        title: "Couldn't submit your order",
        description: 'Your parts are saved. Please try again.',
        variant: 'destructive',
      });
      setIsSubmitting(false);
    } catch (err: any) {
      console.error("Order placement failed:", err);
      if (err?.response?.status === 409) {
        setEstimateRetryNonce((n) => n + 1);
      }
      toast({
        title: "Couldn't submit your order",
        description: extractErrorMessage(err, 'Your parts are saved. Please try again.'),
        variant: 'destructive',
      });
      setIsSubmitting(false);
    }
  };

  return (
    <div className="mx-auto max-w-6xl space-y-8 pb-10">
      {/* Header */}
      <div className="flex items-start justify-between gap-4 rounded-3xl border border-border/70 bg-gradient-to-br from-card/90 via-card/75 to-background/60 p-6 shadow-card">
        <div className="animate-fade-in">
          <div className="flex items-center gap-3 mb-2">
            <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-primary/10 text-primary ring-1 ring-primary/20">
              <CreditCard className="h-5 w-5" />
            </div>
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.28em] text-primary/90">Checkout</p>
              <h1 className="text-3xl font-bold text-foreground">{reviewBeforePayment ? 'Submit for review' : 'Complete your order'}</h1>
            </div>
          </div>
          <p className="max-w-xl text-sm text-muted-foreground sm:ml-[56px]">
            {reviewBeforePayment
              ? 'Our team checks the whole order (parts already priced keep their price) and sends one quote to My quotes, usually within 1 business day. You pay only after you accept it.'
              : 'Review your cart, choose delivery, and enter contact details in one clean step.'}
          </p>
        </div>
        <button onClick={() => navigate('/')} className="btn-secondary shrink-0 self-start">
          <ArrowLeft className="h-4 w-4" />
          Back to Upload
        </button>
      </div>

      <div className="space-y-8">
        <div className="rounded-3xl border border-border/70 bg-card/50 p-6 shadow-card backdrop-blur-sm">
          <div className="mb-4 flex items-center justify-between gap-3">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.24em] text-primary">Cart</p>
              <h2 className="mt-1 text-lg font-semibold text-foreground">Review your parts</h2>
            </div>
            <span className="rounded-full border border-border bg-background/70 px-3 py-1 text-sm text-muted-foreground font-mono">
              {displayItems.length} items
            </span>
          </div>

          <div className="space-y-3">
            {displayItems.map((item, index) => (
              <div
                key={item.id}
                className="relative grid grid-cols-[88px_minmax(0,1fr)] items-center gap-4 rounded-2xl border border-border/70 bg-background/40 px-4 py-4 pr-24 shadow-sm transition-transform duration-200 hover:-translate-y-0.5 hover:border-primary/30"
                style={{ animationDelay: `${index * 50}ms` }}
              >
                <div className="flex h-16 w-16 items-center justify-center rounded-2xl border border-border/70 bg-gradient-to-br from-muted/90 to-muted/40 text-muted-foreground shadow-inner overflow-hidden">
                  <CheckoutItemThumbnail item={item} />
                </div>

                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <p className="truncate text-base font-semibold text-foreground">
                      {item.name}
                    </p>
                    <span className="inline-flex shrink-0 items-center rounded-full border border-primary/20 bg-primary/10 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-[0.16em] text-primary">
                      x{item.quantity}
                    </span>
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                    <span className="rounded-full border border-border bg-background/60 px-2.5 py-1">
                      {item.material}
                    </span>
                    <span className="rounded-full border border-border bg-background/60 px-2.5 py-1">
                      {item.color}
                    </span>
                    <span className="rounded-full border border-border bg-background/60 px-2.5 py-1">
                      Qty {item.quantity}
                    </span>
                  </div>
                </div>

                <div className="absolute right-4 top-1/2 flex -translate-y-1/2 flex-col items-end gap-2">
                  {inReview(item) ? (
                    <p className="text-right text-xs font-medium text-amber-700 dark:text-amber-400" title={item.reviewReason ?? undefined}>
                      Manual review
                      <span className="block font-normal text-muted-foreground">Priced in our quote</span>
                    </p>
                  ) : (
                    <p className="font-mono text-base font-semibold text-foreground">
                      ₹{item.totalPrice.toLocaleString('en-IN', {
                        minimumFractionDigits: 2,
                        maximumFractionDigits: 2,
                      })}
                    </p>
                  )}
                  {/* The server removes parts only from a checkout draft
                      (model_confirmed), and never the last one (#402). */}
                  {(!orderId || (fetchedOrder?.status === 'model_confirmed' && displayItems.length > 1)) && (
                    <button
                      onClick={() => handleRemoveItem(item.id, item.name)}
                      className="group/btn flex h-7 items-center justify-center gap-1.5 rounded-lg border border-border/50 bg-background/50 px-2 text-xs font-medium text-muted-foreground transition-all hover:border-destructive/30 hover:bg-destructive/10 hover:text-destructive"
                      title="Remove item"
                    >
                      <Trash2 className="h-3.5 w-3.5 transition-transform group-hover/btn:scale-110" />
                      <span>Remove</span>
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="grid gap-6 lg:grid-cols-[1.2fr_0.8fr]">
          <div className="space-y-6">
            <div className="rounded-3xl border border-border/70 bg-card/50 p-6 shadow-card">
              <div className="mb-5 flex items-start justify-between gap-4">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-[0.24em] text-primary">Contact</p>
                  <h2 className="mt-1 text-lg font-semibold text-foreground">Customer details</h2>
                  <p className="mt-1 text-sm text-muted-foreground">Tell us who to contact about this order.</p>
                </div>
                <span className="rounded-full border border-primary/20 bg-primary/10 px-3 py-1 text-xs font-medium text-primary">
                  Required
                </span>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <label className="space-y-2 sm:col-span-2">
                  <span className={labelClass}>Full name</span>
                  <input
                    type="text"
                    value={customer.fullName}
                    onChange={(e) => {
                      setCustomer({ ...customer, fullName: e.target.value });
                      if (errors.fullName) setErrors((prev) => ({ ...prev, fullName: undefined }));
                    }}
                    className={cn(inputShellClass, errors.fullName && 'border-destructive focus:border-destructive')}
                    placeholder="Enter full name"
                  />
                  {errors.fullName && <p className="text-xs text-destructive">{errors.fullName}</p>}
                </label>

                <label className="space-y-2 sm:col-span-2">
                  <span className={labelClass}>Company</span>
                  <input
                    type="text"
                    value={customer.company}
                    onChange={(e) => setCustomer({ ...customer, company: e.target.value })}
                    className={inputShellClass}
                    placeholder="Company name (optional)"
                  />
                </label>

                <label className="space-y-2">
                  <span className={labelClass}>Email</span>
                  <input
                    type="email"
                    value={customer.email}
                    onChange={(e) => {
                      setCustomer({ ...customer, email: e.target.value });
                      if (errors.email) setErrors((prev) => ({ ...prev, email: undefined }));
                    }}
                    className={cn(inputShellClass, errors.email && 'border-destructive focus:border-destructive')}
                    placeholder="name@company.com"
                  />
                  {errors.email && <p className="text-xs text-destructive">{errors.email}</p>}
                </label>

                <label className="space-y-2">
                  <span className={labelClass}>Phone</span>
                  <input
                    type="tel"
                    value={customer.phone}
                    onChange={(e) => {
                      setCustomer({ ...customer, phone: e.target.value });
                      if (errors.phone) setErrors((prev) => ({ ...prev, phone: undefined }));
                    }}
                    className={cn(inputShellClass, errors.phone && 'border-destructive focus:border-destructive')}
                    placeholder="Phone number"
                  />
                  {errors.phone && <p className="text-xs text-destructive">{errors.phone}</p>}
                </label>

                {/* "Create a password" only makes sense for a guest -- a
                    customer who's already logged in has an account and a
                    password already; showing this unconditionally asked a
                    logged-in customer to set a NEW password mid-checkout
                    for no reason. Found live 2026-09-02. */}
                {!isCustomerLoggedIn && (
                <div className="sm:col-span-2 space-y-3 rounded-2xl border border-border/60 bg-background/30 p-4">
                  <label className="flex items-center gap-3 cursor-pointer select-none">
                    <Checkbox
                      checked={createAccount}
                      onCheckedChange={(checked) => {
                        const isChecked = checked === true;
                        setCreateAccount(isChecked);
                        if (!isChecked) {
                          setPassword('');
                          setErrors((prev) => ({ ...prev, password: undefined }));
                        }
                      }}
                    />
                    <span className="text-sm font-medium text-foreground">
                      Create a password to track your orders
                    </span>
                  </label>

                  {createAccount && (
                    <div className="space-y-2 pl-7">
                      <span className={labelClass}>Password</span>
                      <div className="relative">
                        <input
                          type={showPassword ? 'text' : 'password'}
                          value={password}
                          onChange={(e) => setPassword(e.target.value)}
                          className={cn(inputShellClass, 'pr-10')}
                          placeholder={`At least ${PASSWORD_MIN_LENGTH} characters`}
                        />
                        <button
                          type="button"
                          onClick={() => setShowPassword((s) => !s)}
                          className="absolute inset-y-0 right-0 flex items-center pr-3 text-muted-foreground hover:text-foreground transition-colors"
                          aria-label={showPassword ? 'Hide password' : 'Show password'}
                        >
                          {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                        </button>
                      </div>
                      {errors.password && (
                        <p className="text-xs text-destructive">{errors.password}</p>
                      )}
                      <p className="text-xs text-muted-foreground">
                        We'll use this so you can log in later and see all your orders in one place.
                        If this email already has an account, your order still goes through as a
                        guest and no new account is created.
                      </p>
                    </div>
                  )}
                </div>
                )}
              </div>
            </div>

            <div className="rounded-3xl border border-border/70 bg-card/50 p-6 shadow-card">
              <div className="mb-5 flex items-start justify-between gap-4">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-[0.24em] text-primary">Delivery</p>
                  <h2 className="mt-1 text-lg font-semibold text-foreground">Address and method</h2>
                  <p className="mt-1 text-sm text-muted-foreground">Pickup does not require a full delivery address.</p>
                </div>
                <span className="rounded-full border border-border bg-background/70 px-3 py-1 text-xs font-medium text-muted-foreground">
                  Optional for pickup
                </span>
              </div>

              <div className="grid gap-4">
                <label className="space-y-2">
                  <span className={labelClass}>Address line 1</span>
                  <input
                    type="text"
                    value={delivery.address?.line1}
                    onChange={(e) => {
                      setDelivery({
                        ...delivery,
                        address: { ...delivery.address!, line1: e.target.value },
                      });
                      if (errors.addressLine1) setErrors((prev) => ({ ...prev, addressLine1: undefined }));
                    }}
                    className={cn(inputShellClass, errors.addressLine1 && 'border-destructive focus:border-destructive')}
                    placeholder="Street address, building, suite"
                  />
                  {errors.addressLine1 && <p className="text-xs text-destructive">{errors.addressLine1}</p>}
                </label>

                <label className="space-y-2">
                  <span className={labelClass}>Address line 2</span>
                  <input
                    type="text"
                    value={delivery.address?.line2}
                    onChange={(e) =>
                      setDelivery({
                        ...delivery,
                        address: { ...delivery.address!, line2: e.target.value },
                      })
                    }
                    className={inputShellClass}
                    placeholder="Landmark, area, floor"
                  />
                </label>

                <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                  <label className="space-y-2 sm:col-span-1 lg:col-span-2">
                    <span className={labelClass}>City</span>
                    <input
                      type="text"
                      value={delivery.address?.city}
                      onChange={(e) => {
                        setDelivery({
                          ...delivery,
                          address: { ...delivery.address!, city: e.target.value },
                        });
                        if (errors.city) setErrors((prev) => ({ ...prev, city: undefined }));
                      }}
                      className={cn(inputShellClass, errors.city && 'border-destructive focus:border-destructive')}
                      placeholder="City"
                    />
                    {errors.city && <p className="text-xs text-destructive">{errors.city}</p>}
                  </label>

                  <label className="space-y-2 sm:col-span-1 lg:col-span-2">
                    <span className={labelClass}>State</span>
                    <input
                      type="text"
                      value={delivery.address?.state}
                      onChange={(e) => {
                        setDelivery({
                          ...delivery,
                          address: { ...delivery.address!, state: e.target.value },
                        });
                        if (errors.state) setErrors((prev) => ({ ...prev, state: undefined }));
                      }}
                      className={cn(inputShellClass, errors.state && 'border-destructive focus:border-destructive')}
                      placeholder="State"
                    />
                    {errors.state && <p className="text-xs text-destructive">{errors.state}</p>}
                  </label>

                  <label className="space-y-2">
                    <span className={labelClass}>PIN code</span>
                    <input
                      type="text"
                      value={delivery.address?.postalCode}
                      onChange={(e) => {
                        setDelivery({
                          ...delivery,
                          address: { ...delivery.address!, postalCode: e.target.value },
                        });
                        if (errors.postalCode) setErrors((prev) => ({ ...prev, postalCode: undefined }));
                      }}
                      className={cn(inputShellClass, errors.postalCode && 'border-destructive focus:border-destructive')}
                      placeholder="PIN"
                    />
                    {errors.postalCode && <p className="text-xs text-destructive">{errors.postalCode}</p>}
                  </label>

                  <label className="space-y-2">
                    <span className={labelClass}>Method</span>
                    <select
                      value={delivery.method}
                      onChange={(e) => handleDeliveryMethodChange(e.target.value as DeliveryInfo['method'])}
                      className={inputShellClass}
                    >
                      <option value="pickup">Pickup</option>
                      <option value="courier">Courier</option>
                    </select>
                  </label>
                </div>
              </div>
            </div>

            <div className="rounded-3xl border border-border/70 bg-card/50 p-6 shadow-card">
              <div className="mb-4 flex items-start justify-between gap-4">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-[0.24em] text-primary">Delivery</p>
                  <h2 className="mt-1 text-lg font-semibold text-foreground">Delivery option</h2>
                </div>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                {deliveryOptions.map((option) => {
                  const selected = delivery.method === option.method;
                  return (
                    <button
                      key={option.method}
                      type="button"
                      onClick={() => handleDeliveryMethodChange(option.method)}
                      className={cn(
                        'flex h-full flex-col justify-between gap-3 rounded-md border p-4 text-left transition-all',
                        selected
                          ? 'border-primary/50 bg-primary/10 shadow-sm'
                          : 'border-border bg-background/40 hover:border-primary/40 hover:bg-background'
                      )}
                    >
                      <div className="flex w-full items-start justify-between gap-3">
                        <div className="flex items-center gap-3 min-w-0">
                          <div
                            className={cn(
                              'flex h-9 w-9 shrink-0 items-center justify-center rounded-md',
                              selected ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'
                            )}
                          >
                            <option.icon className="h-4 w-4" />
                          </div>
                          <div className="min-w-0">
                            <p className="text-sm font-semibold text-foreground leading-tight">{option.label}</p>
                            {option.description && (
                              <p className="mt-0.5 text-xs text-muted-foreground">{option.description}</p>
                            )}
                          </div>
                        </div>
                        <span
                          className={cn(
                            'mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full border transition-colors',
                            selected ? 'border-primary bg-primary' : 'border-muted-foreground/40'
                          )}
                          aria-hidden="true"
                        >
                          {selected && <span className="h-1.5 w-1.5 rounded-full bg-primary-foreground" />}
                        </span>
                      </div>

                      <div className="flex w-full items-center justify-between border-t border-border/60 pt-2.5">
                        <span className="text-[11px] uppercase tracking-wider text-muted-foreground">
                          Charge
                        </span>
                        <span
                          className="font-mono text-xs font-medium text-foreground"
                          data-testid={`delivery-option-cost-${option.method}`}
                        >
                          {option.method === 'pickup'
                            ? 'Free'
                            : reviewBeforePayment
                              ? 'To be quoted'
                              : isEstimatingShipping
                                ? 'Calculating...'
                                : shippingEstimateError || courierEstimate === null
                                  ? 'Unavailable'
                                  : `₹${inr(courierEstimate.deliveryCost)}`}
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>

          <div className="space-y-4">
            <div className="sticky top-6 rounded-3xl border border-border/70 bg-card/50 p-6 shadow-card backdrop-blur-sm">
              <div className="mb-4 flex items-center justify-between">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-[0.24em] text-primary">Summary</p>
                  <h2 className="mt-1 text-lg font-semibold text-foreground">{isReview ? 'Estimate' : 'Order total'}</h2>
                </div>
                <button
                  type="button"
                  onClick={handleClearCart}
                  className="rounded-full border border-border bg-background/70 px-3 py-1 text-xs font-medium text-muted-foreground transition-colors hover:border-destructive/30 hover:text-destructive"
                >
                  Clear all
                </button>
              </div>

              <div className="space-y-3 rounded-2xl border border-border/60 bg-background/40 p-4 text-sm">
                <div className="flex justify-between">
                  <span className="text-muted-foreground">{isReview ? 'Ready parts' : 'Subtotal'}</span>
                  <span className="font-mono text-foreground">₹{inr(subtotal)}</span>
                </div>
                {isReview && reviewCount > 0 && (
                  <div className="flex justify-between" data-testid="review-parts-row">
                    <span className="text-muted-foreground">
                      {reviewCount} {reviewCount === 1 ? 'part' : 'parts'} in manual review
                    </span>
                    <span className="text-foreground">In our quote</span>
                  </div>
                )}
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Delivery</span>
                  <span className="font-mono text-foreground" data-testid="checkout-shipping-cost">
                    {delivery.method === 'pickup'
                      ? 'Free'
                      : reviewBeforePayment
                        ? 'To be quoted'
                        : isEstimatingShipping
                          ? 'Calculating...'
                          : shippingCost === null
                            ? 'Unavailable'
                            : `₹${inr(shippingCost)}`}
                  </span>
                </div>
                {delivery.method === 'courier' && !reviewBeforePayment && shippingEstimateError && (
                  <div
                    className="flex items-center justify-between gap-2 rounded-xl border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
                    data-testid="shipping-estimate-error"
                    role="alert"
                  >
                    <span>{shippingEstimateError}</span>
                    <button
                      type="button"
                      onClick={() => setEstimateRetryNonce((n) => n + 1)}
                      className="shrink-0 font-semibold underline hover:no-underline"
                    >
                      Retry
                    </button>
                  </div>
                )}
                <div className="flex justify-between">
                  <span className="text-muted-foreground">GST (18%)</span>
                  <span className="font-mono text-foreground">₹{inr(tax)}</span>
                </div>
              </div>

              <div className="mt-4 border-t border-border/70 pt-4">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-foreground">{isReview ? 'Estimated total' : 'Total'}</span>
                  <span className="font-mono text-2xl font-bold text-foreground" data-testid="checkout-total">
                    {total !== null ? `₹${inr(total)}` : '—'}
                  </span>
                </div>
                {isReview && (
                  <p className="mt-2 text-xs text-muted-foreground" data-testid="review-estimate-note">
                    Nothing is charged now. The final quote comes in My quotes
                    {reviewCount > 0 ? ', including the parts in review' : ''}; you pay only after you accept it.
                  </p>
                )}
              </div>

              <button
                onClick={handleSubmit}
                disabled={isSubmitting || !isFormValid || !isShippingConfirmed}
                className={cn(
                  'mt-6 w-full py-3.5 text-sm font-bold uppercase tracking-wider rounded-2xl transition-all duration-300',
                  isFormValid && isShippingConfirmed && !isSubmitting
                    ? 'bg-primary text-primary-foreground hover:bg-primary/90 hover:-translate-y-0.5 shadow-glow cursor-pointer'
                    : 'bg-secondary text-muted-foreground border border-border opacity-50 cursor-not-allowed'
                )}
              >
                {isSubmitting ? (
                  <span className="inline-flex items-center gap-2">
                    <Clock className="h-4 w-4 animate-spin" />
                    Processing...
                  </span>
                ) : (
                  reviewBeforePayment ? 'Submit for review' : 'Place order'
                )}
              </button>

              {!isFormValid && (
                <p className="mt-2 text-center text-xs text-amber-800 dark:text-amber-500/90 font-medium">
                  Please complete all required customer &amp; delivery fields to continue.
                </p>
              )}

              <p className="mt-3 text-center text-xs text-muted-foreground">
                By placing this order, you agree to our terms and conditions
              </p>
            </div>
          </div>
        </div>
      </div>

      <Dialog open={showCourierQuoteNotice} onOpenChange={setShowCourierQuoteNotice}>
        <DialogContent className="sm:max-w-md rounded-md" data-testid="courier-quote-notice-dialog">
          <div className="flex items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
              <Truck className="h-5 w-5" />
            </div>
            <div className="space-y-2">
              <DialogTitle className="text-base font-semibold text-foreground">
                Standard Courier Delivery Charges
              </DialogTitle>
              <p className="text-sm text-muted-foreground leading-relaxed">
                Delivery charges will be quoted by our internal team. You can review, approve, or decline the full final quote before paying.
              </p>
            </div>
          </div>
          <div className="mt-4 flex justify-end">
            <button
              type="button"
              onClick={() => setShowCourierQuoteNotice(false)}
              className="btn-primary rounded-md px-5 py-2 text-sm"
            >
              Got it
            </button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
