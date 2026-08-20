/**
 * Frontend Money Utilities (INR Paise & Formatting)
 */

/**
 * Flat 18% GST applied to every order/quote total across the frontend.
 * This is a placeholder, not real tax logic -- there's no real GST/
 * place-of-supply handling yet (see CLAUDE.md's pricing architecture
 * notes). Kept here as the single source of truth so a future real-tax
 * implementation only needs one edit point on the frontend side, instead
 * of hunting down every hardcoded `0.18` (previously duplicated across
 * customerJobStore.ts, internalQuoteStore.ts, and CheckoutPage.tsx).
 */
export const GST_RATE = 0.18;

/**
 * Convert Rupees to integer Paise (minor units).
 */
export function toPaise(rupees: number | null | undefined): number | null {
  if (rupees === null || rupees === undefined || isNaN(rupees)) {
    return null;
  }
  return Math.round(rupees * 100);
}

/**
 * Convert Paise (minor units) to Rupees.
 */
export function fromPaise(paise: number | null | undefined): number | null {
  if (paise === null || paise === undefined || isNaN(paise)) {
    return null;
  }
  return paise / 100.0;
}

/**
 * Format paise or rupees as INR string (e.g. ₹1,234.50).
 */
export function formatINR(
  amount: number | null | undefined,
  isPaise: boolean = true,
  showSymbol: boolean = true
): string {
  if (amount === null || amount === undefined || isNaN(amount)) {
    return showSymbol ? '₹0.00' : '0.00';
  }
  const rupees = isPaise ? amount / 100.0 : amount;
  const formatted = new Intl.NumberFormat('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(rupees);

  return showSymbol ? `₹${formatted}` : formatted;
}
