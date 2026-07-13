// ════════════════════════════════════════════════════════════════
// Pricing Engine — Modular, configuration-driven charge calculator
// ════════════════════════════════════════════════════════════════
// Each charge type is defined as a ChargeRule. New charges can be
// added by simply appending to the CHARGE_RULES array without
// modifying the core calculation logic.
// ════════════════════════════════════════════════════════════════

export interface PricingInput {
  /** Material cost (mass × pricePerGram) */
  materialCost: number;
  /** Support structure cost */
  supportCost: number;
  /** Print time from slicer, in seconds */
  printTimeSeconds: number;
  /** Volume in mm³ */
  volumeMm3: number;
  /** Bounding box dimensions [x, y, z] in mm */
  boundingBox?: [number, number, number];
  /** Number of parts in assembly (if applicable) */
  quantity: number;
  /** Mass in grams */
  massGrams: number;
}

export interface ChargeResult {
  key: string;
  label: string;
  /** Human-readable description shown in UI when value > 0 */
  description?: string;
  amount: number;
}

export interface PricingOutput {
  materialCost: number;
  supportCost: number;
  printingCost: number;
  charges: ChargeResult[];
  /** Sum of all charges */
  totalCharges: number;
  /** Unit price = materialCost + supportCost + printingCost + totalCharges */
  unitPrice: number;
  /** Total = unitPrice × quantity */
  totalPrice: number;
}

// ════════════════════════════════════════════════════════════════
// Charge Rules — add new ones here
// ════════════════════════════════════════════════════════════════

export interface ChargeRule {
  key: string;
  label: string;
  /** If false, this charge is skipped entirely */
  enabled: boolean;
  /** Calculate the charge amount given the pricing inputs */
  calculate: (input: PricingInput) => ChargeResult;
}

// ── Constants ──────────────────────────────────────────────────
const MINIMUM_OPERATION_COST = 100;      // ₹100 flat
const COST_PER_ADDITIONAL_HOUR = 100;    // ₹100 per extra hour
const BASE_PRINT_HOURS_INCLUDED = 1;     // First hour included in base printing cost

// ════════════════════════════════════════════════════════════════
// Rule Definitions
// ════════════════════════════════════════════════════════════════

const CHARGE_RULES: ChargeRule[] = [
  // ── Minimum Operation Cost ─────────────────────────────────
  {
    key: 'minimum_operation',
    label: 'Minimum Operation Cost',
    enabled: true,
    calculate: (input) => {
      // Apply when parts are more than 300 grams
      const isHeavyPart = input.massGrams > 300;

      return {
        key: 'minimum_operation',
        label: 'Minimum Operation Cost',
        amount: isHeavyPart ? MINIMUM_OPERATION_COST : 0,
      };
    },
  },

  // ── Subsequent Print Cost ──────────────────────────────────
  {
    key: 'subsequent_print',
    label: 'Subsequent Print Cost',
    enabled: true,
    calculate: (input) => {
      const totalPrintHours = input.printTimeSeconds / 3600;
      const additionalHours = Math.max(0, Math.ceil(totalPrintHours - BASE_PRINT_HOURS_INCLUDED));
      const cost = additionalHours * COST_PER_ADDITIONAL_HOUR;

      return {
        key: 'subsequent_print',
        label: 'Subsequent Print Cost',
        description: additionalHours > 0
          ? `${additionalHours} Hour${additionalHours > 1 ? 's' : ''} × ₹${COST_PER_ADDITIONAL_HOUR}`
          : undefined,
        amount: cost,
      };
    },
  },

  // ════════════════════════════════════════════════════════════
  // Future charge rules can be added here without modifying
  // the core calculatePrice function:
  //
  // - Support Removal
  // - Sanding & Finishing
  // - Painting
  // - Vapor Smoothing
  // - CNC Finishing
  // - Express Manufacturing
  // - Packaging Charges
  // - Shipping Charges
  // - GST
  // - Discounts
  // - Coupon Codes
  // ════════════════════════════════════════════════════════════
];

// ════════════════════════════════════════════════════════════════
// Core Calculation
// ════════════════════════════════════════════════════════════════

/**
 * Compute the full pricing breakdown including all enabled charge rules.
 */
export function calculatePrice(input: PricingInput): PricingOutput {
  const { materialCost, supportCost, quantity } = input;

  // Base printing cost = material + support (already calculated by slicer)
  const printingCost = 0; // Currently folded into materialCost; reserved for future machine-time pricing

  // Run all enabled charge rules
  const charges = CHARGE_RULES
    .filter((rule) => rule.enabled)
    .map((rule) => rule.calculate(input));

  const totalCharges = charges.reduce((sum, c) => sum + c.amount, 0);
  const unitPrice = materialCost + supportCost + printingCost + totalCharges;
  const totalPrice = unitPrice * quantity;

  return {
    materialCost,
    supportCost,
    printingCost,
    charges,
    totalCharges,
    unitPrice,
    totalPrice,
  };
}

/**
 * Get all registered charge rule keys (for future admin UI)
 */
export function getChargeRuleKeys(): string[] {
  return CHARGE_RULES.map((r) => r.key);
}
