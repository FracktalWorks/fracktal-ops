import axios from 'axios';
import { getAuthHeaders } from '@/lib/api';

// Razorpay's Checkout.js is loaded via a <script> tag in index.html, not
// an npm package -- avoids load-order races with the widget's global
// constructor. Extracted from CheckoutPage.tsx (2026-08-29) so
// QuoteDetailPage.tsx's "pay for an accepted quote" flow can open the
// exact same widget/confirmation flow instead of a second, drift-prone copy.
declare global {
  interface Window {
    Razorpay: any;
  }
}

export interface PaymentIntent {
  keyId: string;
  amount: number;
  currency: string;
  intentId: string;
  orderNumber: string;
}

/** Opens Razorpay's Checkout.js widget for an already-created payment
 * intent. Resolves when the widget reports success, rejects (with message
 * 'Payment cancelled') if the customer dismisses it. Does NOT by itself
 * confirm payment actually succeeded -- see pollForOrderPaid, the webhook
 * is the only trusted source of truth for that. */
export function openRazorpayCheckout(
  intent: PaymentIntent,
  prefill: { name?: string; email?: string; contact?: string },
): Promise<void> {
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
