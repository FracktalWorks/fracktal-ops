import axios from 'axios';
import { getAuthHeaders } from '@/lib/api';
import { openRazorpayCheckout, pollForOrderPaid } from '@/lib/razorpay';

export interface CustomerInfo {
  name?: string;
  email?: string;
  phone?: string;
}

export interface RetryPaymentOptions {
  customer?: CustomerInfo;
  onToast?: (toastProps: {
    title: string;
    description: string;
    variant?: 'default' | 'destructive';
  }) => void;
  timeoutMs?: number;
}

export type RetryPaymentOutcome =
  | 'paid'
  | 'confirming'
  | 'cancelled'
  | 'already_paid'
  | 'conflict'
  | 'failed';

export interface RetryPaymentResult {
  outcome: RetryPaymentOutcome;
  orderPaid: boolean;
  message?: string;
}

/**
 * Shared helper for retrying payments for `pending_payment` orders.
 * 
 * 1. Validates that the order is still `pending_payment` via live GET request.
 *    If already paid or status changed, alerts customer and aborts without opening Razorpay.
 * 2. Calls the backend endpoint POST /orders/{orderId}/payment-intent.
 * 3. Opens Razorpay Checkout with the returned payment intent.
 * 4. Polls the backend until the order becomes `paid` or polling times out.
 * 5. Returns whether the result is `paid`, `confirming`, or cancelled/failed.
 * 
 * NOTE: The backend payment webhook is the trusted source of truth.
 * This helper does NOT update payment status locally.
 */
export async function retryOrderPayment(
  orderId: string,
  backendUrl: string,
  options: RetryPaymentOptions = {},
): Promise<RetryPaymentResult> {
  const { customer, onToast, timeoutMs = 30_000 } = options;

  try {
    // 1. Re-check live order state before opening widget to guard against stale UI
    try {
      const { data: latestOrder } = await axios.get(
        `${backendUrl}/customers/orders/${orderId}`,
        { headers: getAuthHeaders() },
      );
      if (
        latestOrder &&
        latestOrder.status !== 'pending_payment' &&
        latestOrder.status !== 'quote_approved'
      ) {
        // paidAt stays set after the status moves on from 'paid' (#449 H2).
        const isPaid = latestOrder.status === 'paid' || !!latestOrder.paidAt;
        if (onToast) {
          onToast({
            title: isPaid ? 'Order Already Paid' : 'Order Status Changed',
            description: isPaid
              ? 'This order has already been paid. Payment retry is not needed.'
              : `This order is now ${latestOrder.status}. Payment is not required.`,
            variant: isPaid ? 'default' : 'destructive',
          });
        }
        return {
          outcome: isPaid ? 'already_paid' : 'conflict',
          orderPaid: isPaid,
          message: isPaid ? 'Order already paid' : `Order is ${latestOrder.status}`,
        };
      }
    } catch {
      // If fetching latest order fails (transient network or guest order),
      // proceed to payment-intent which performs authoritative backend checks.
    }

    // 2. Request payment intent from backend
    const { data: intent } = await axios.post(
      `${backendUrl}/orders/${orderId}/payment-intent`,
      {},
      { headers: getAuthHeaders() },
    );

    // 3. Open Razorpay Checkout widget
    await openRazorpayCheckout(intent, {
      name: customer?.name,
      email: customer?.email,
      contact: customer?.phone,
    });

    // 4. Poll until order status updates to paid
    const confirmed = await pollForOrderPaid(orderId, backendUrl, timeoutMs);
    if (confirmed) {
      if (onToast) {
        onToast({
          title: 'Payment Successful',
          description: 'Your payment was completed successfully.',
        });
      }
      return {
        outcome: 'paid',
        orderPaid: true,
      };
    } else {
      if (onToast) {
        onToast({
          title: 'Payment confirming',
          description: "We're confirming your payment with the bank. Please refresh the page in a few minutes.",
        });
      }
      return {
        outcome: 'confirming',
        orderPaid: false,
        message: 'Payment received but confirmation is pending.',
      };
    }
  } catch (err: any) {
    if (err?.response?.status === 409) {
      const detail = err.response.data?.detail || 'This order is no longer pending payment.';
      if (onToast) {
        onToast({
          title: 'Order Status Changed',
          description: detail,
          variant: 'destructive',
        });
      }
      return {
        outcome: 'conflict',
        orderPaid: false,
        message: detail,
      };
    }

    const isCancelled = err?.message === 'Payment cancelled';
    if (onToast) {
      onToast({
        title: 'Payment not completed',
        description: isCancelled
          ? 'Payment was cancelled. You can retry when you are ready.'
          : 'Payment did not complete. Please try again.',
        variant: 'destructive',
      });
    }

    return {
      outcome: isCancelled ? 'cancelled' : 'failed',
      orderPaid: false,
      message: err?.message || 'Payment failed',
    };
  }
}
