import { useEffect, useState } from 'react';

/**
 * Review before payment (decided 2026-10-14): while instant payment is off
 * (Admin > App Settings > instant_payment_enabled), Continue submits every
 * part for engineer review, checkout takes no payment, and the customer pays
 * the staff quote after accepting it. The server decides on its own; this is
 * only so the page shows the right words and steps.
 */
const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

type CheckoutMode = { reviewBeforePayment: boolean; onlinePaymentsEnabled: boolean };

// Safe defaults: review, and online payment off (no Pay button) until told.
const SAFE: CheckoutMode = { reviewBeforePayment: true, onlinePaymentsEnabled: false };
let cached: Promise<CheckoutMode> | null = null;

export function fetchCheckoutMode(): Promise<CheckoutMode> {
  if (!cached) {
    cached = fetch(`${BACKEND}/api/customers/checkout-mode`)
      .then((r) => (r.ok ? r.json() : SAFE))
      .then((d) => ({
        reviewBeforePayment: d?.reviewBeforePayment !== false,
        onlinePaymentsEnabled: d?.onlinePaymentsEnabled === true,
      }))
      .catch(() => SAFE);
  }
  return cached;
}

export function fetchReviewBeforePayment(): Promise<boolean> {
  return fetchCheckoutMode().then((m) => m.reviewBeforePayment);
}

/** For tests: forget the cached mode. */
export function resetCheckoutModeCache(): void {
  cached = null;
}

/** True until told otherwise: review is the safe default. */
export function useReviewBeforePayment(): boolean {
  const [review, setReview] = useState(true);
  useEffect(() => {
    let alive = true;
    fetchReviewBeforePayment().then((v) => alive && setReview(v));
    return () => {
      alive = false;
    };
  }, []);
  return review;
}

/**
 * Online payment (Admin > App Settings > online_payments_enabled, off while
 * payments are paused, 2026-12-23). Off: no Pay / Retry Payment buttons; the
 * customer is told our team will contact them with payment details, and staff
 * record the payment on the order page. False until the server says otherwise.
 */
export function useOnlinePayments(): boolean {
  const [online, setOnline] = useState(false);
  useEffect(() => {
    let alive = true;
    fetchCheckoutMode().then((m) => alive && setOnline(m.onlinePaymentsEnabled));
    return () => {
      alive = false;
    };
  }, []);
  return online;
}

/** What the customer reads instead of a Pay button while online payment is off. */
export const OFFLINE_PAYMENT_NOTE = "Our team will send you payment details. We start production as soon as your payment is received. You don't need to do anything until then.";
