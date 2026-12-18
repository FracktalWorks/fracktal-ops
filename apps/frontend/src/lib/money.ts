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

/**
 * Normalize a numeric value for `<input type="number">` fields, stripping
 * Float32/Float64 binary representation artifacts (e.g. `1.2400000095367432` -> `"1.24"`,
 * `0.6000000238418579` -> `"0.6"`) while preserving meaningful higher precision
 * such as `1.23456789`.
 */
export function normalizeNumericInput(
  value: number | null | undefined,
  options?: { decimals?: number; fallback?: string }
): string {
  const fallback = options?.fallback ?? '';
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return fallback;
  }
  const safeValue = Object.is(value, -0) ? 0 : value;
  if (options?.decimals !== undefined) {
    const rounded = Number(safeValue.toFixed(options.decimals));
    return (Object.is(rounded, -0) ? 0 : rounded).toFixed(options.decimals);
  }
  if (safeValue === 0) {
    return '0';
  }
  const f64Clean = Number(safeValue.toPrecision(12));
  const f32Candidate = Number(safeValue.toPrecision(7));
  const cleaned = Math.fround(f32Candidate) === safeValue ? f32Candidate : f64Clean;
  return String(Object.is(cleaned, -0) ? 0 : cleaned);
}

/**
 * Format a rupee amount for currency `<input type="number">` fields to exactly
 * two decimal places (e.g. `327.8800048828125` -> `"327.88"`).
 */
export function formatCurrencyInput(amount: number | null | undefined): string {
  return normalizeNumericInput(amount, { decimals: 2, fallback: '0.00' });
}
