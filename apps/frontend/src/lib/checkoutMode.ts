import { useEffect, useState } from 'react';

/**
 * Review before payment (decided 2026-10-14): while instant payment is off
 * (Admin > App Settings > instant_payment_enabled), Continue submits every
 * part for engineer review, checkout takes no payment, and the customer pays
 * the staff quote after accepting it. The server decides on its own; this is
 * only so the page shows the right words and steps.
 */
const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

let cached: Promise<boolean> | null = null;

export function fetchReviewBeforePayment(): Promise<boolean> {
  if (!cached) {
    cached = fetch(`${BACKEND}/api/customers/checkout-mode`)
      .then((r) => (r.ok ? r.json() : { reviewBeforePayment: true }))
      .then((d) => d?.reviewBeforePayment !== false)
      .catch(() => true);
  }
  return cached;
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
