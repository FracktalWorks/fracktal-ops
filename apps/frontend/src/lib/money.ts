/**
 * Frontend Money Utilities (INR Paise & Formatting)
 */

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
