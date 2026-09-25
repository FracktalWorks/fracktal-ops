import axios from 'axios';
import { getAuthHeaders } from '@/lib/api';
import { retryOrderPayment, RetryPaymentResult, CustomerInfo } from './orderPayment';
export { retryOrderPayment };
export type { RetryPaymentResult, CustomerInfo };


// Razorpay's Checkout.js -- loaded ON DEMAND (loadRazorpayScript below), not
// via a static <script> tag in index.html. A static tag ran Razorpay's SDK
// (and its own internal preloading of payment-method bundles from
// checkout-static-next.razorpay.com) on every single page view, including
// every customer/admin/internal page that never reaches a Pay button --
// wasted bandwidth and the source of a recurring "preloaded but not used"
// console warning on every page. Removed from index.html 2026-09-01;
// openRazorpayCheckout now ensures the script is present right before it's
// actually needed, not before then. Extracted from CheckoutPage.tsx
// (2026-08-29) so QuoteDetailPage.tsx's "pay for an accepted quote" flow
// can open the exact same widget/confirmation flow instead of a second,
// drift-prone copy.
declare global {
  interface Window {
    Razorpay: any;
  }
}

const RAZORPAY_SCRIPT_SRC = 'https://checkout.razorpay.com/v1/checkout.js';
let razorpayScriptPromise: Promise<void> | null = null;

/** Injects Razorpay's Checkout.js the first time it's actually needed, and
 * reuses the same in-flight/completed load on every subsequent call --
 * never double-injects the tag, never re-fetches once loaded. */
function loadRazorpayScript(): Promise<void> {
  if (window.Razorpay) return Promise.resolve();
  if (razorpayScriptPromise) return razorpayScriptPromise;

  razorpayScriptPromise = new Promise<void>((resolve, reject) => {
    const existing = document.querySelector<HTMLScriptElement>(`script[src="${RAZORPAY_SCRIPT_SRC}"]`);
    if (existing) {
      existing.addEventListener('load', () => resolve());
      existing.addEventListener('error', () => reject(new Error('Failed to load Razorpay checkout script')));
      return;
    }
    const script = document.createElement('script');
    script.src = RAZORPAY_SCRIPT_SRC;
    script.async = true;
    script.onload = () => resolve();
    script.onerror = () => reject(new Error('Failed to load Razorpay checkout script'));
    document.body.appendChild(script);
  });
  return razorpayScriptPromise;
}

export interface PaymentIntent {
  keyId: string;
  amount: number;
  currency: string;
  intentId: string;
  orderNumber: string;
}

/** Opens Razorpay's Checkout.js widget for an already-created payment
 * intent, loading the script itself first if it isn't already present.
 * Resolves when the widget reports success, rejects (with message
 * 'Payment cancelled') if the customer dismisses it. Does NOT by itself
 * confirm payment actually succeeded -- see pollForOrderPaid, the webhook
 * is the only trusted source of truth for that. */
export async function openRazorpayCheckout(
  intent: PaymentIntent,
  prefill: { name?: string; email?: string; contact?: string },
): Promise<void> {
  await loadRazorpayScript();
  return new Promise<void>((resolve, reject) => {
    const rzp = new window.Razorpay({
      key: intent.keyId,
      amount: intent.amount,
      currency: intent.currency,
      order_id: intent.intentId,
      name: 'Fracktal Quotes',
      description: `Order ${intent.orderNumber}`,
      prefill,
      handler: () => resolve(),
      modal: { ondismiss: () => reject(new Error('Payment cancelled')) },
    });
    rzp.open();
  });
}

/** Polls until the order flips to "paid" or the deadline passes. The
 * webhook (not this client) is the trusted source of truth for whether
 * payment actually succeeded -- see app/services/payments.py -- so this
 * never shows success before the backend confirms it. */
export async function pollForOrderPaid(orderId: string, backendUrl: string, timeoutMs = 30_000): Promise<boolean> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const { data } = await axios.get(`${backendUrl}/customers/orders/${orderId}`, { headers: getAuthHeaders() });
      if (data?.status === 'paid') return true;
    } catch {
      // transient network/auth hiccup -- keep polling until the deadline
    }
    await new Promise((resolve) => setTimeout(resolve, 2000));
  }
  return false;
}

/** 

 * Shared helper for retrying payments for `pending_payment` orders.
 * Verifies live order status from the backend before opening the checkout widget.
 * If the order is no longer `pending_payment` (e.g. already paid in another tab/webhook),
 * it displays an informative toast and aborts without opening Razorpay.
 * Calls the backend to create an intent, opens checkout, and polls for status.
 * Handles the HTTP 409 (Conflict) case explicitly if the order is no longer pending.
 * Returns true if payment succeeds, false if cancelled/failed/already paid.
 */
export async function processPaymentRetry(
  orderId: string,
  backendUrl: string,
  customerData: CustomerInfo = {},
  onToast: (toastProps: any) => void,
): Promise<boolean> {
  const result = await retryOrderPayment(orderId, backendUrl, {
    customer: customerData,
    onToast,
  });
  return result.orderPaid;
}

