// ===========================================
// INTERNAL PORTAL TYPES
// ===========================================

import type { AnalyzedFile, CustomerInfo, SlicerData } from './customer';

// Internal quote status
export type InternalQuoteStatus = 
  | 'draft' 
  | 'pending_review' 
  | 'approved' 
  | 'sent' 
  | 'accepted' 
  | 'rejected' 
  | 'expired';

// Internal job item config (power mode - includes machine, support, etc.)
export interface InternalJobItemConfig {
  materialId: string;
  color: string;
  infillPercent: number;
  precisionId: string;
  quantity: number;
  // Internal-only fields
  machineId?: string;
  processId?: string;
  /** Supports: 'auto' (default) = generated wherever an overhang needs them;
   *  'off' = print without supports (staff-only choice; priced accordingly). */
  supportMode?: 'auto' | 'off';
  /** Stored on the quote line for production: what's printed ('tree' from the
   *  machine record, or 'none' when supports are off). Derived from supportMode. */
  supportType?: 'none' | 'normal' | 'tree' | 'organic';
  supportDensity?: number;
  wallThickness?: number;
  topBottomLayers?: number;
  internalNotes?: string;
  // The orientation the CUSTOMER's original estimate was priced with (DFM
  // auto-orient recommendation, if they applied one) — carried forward
  // from QuoteLineItem.configJson via OrderItem.quoteLine so re-analyze
  // can reproduce the same slice instead of silently re-slicing in the
  // raw upload orientation. See docs/TEAM-TASKS.md's 2026-08-13 entry.
  rotationXDeg?: number;
  rotationYDeg?: number;
  rotationZDeg?: number;
}

// Internal pricing with overrides
export interface InternalPricing {
  quoteLineId?: string;
  calculatedPrice: number;
  finalPrice: number;
  breakdown: {
    material_cost: number;
    machineTime_price: number;
    support_cost: number;
    post_processing_cost: number;
  };
  margin_price: number;
  marginPercent: number;
  /** Which real machine this price/slice is actually based on — staff-only
   *  data the backend only sends to an authenticated internal/admin caller,
   *  which the internal quote builder always is. Not previously captured
   *  from calculatePrice()'s response at all. */
  resolvedMachine?: {
    id: string;
    name: string;
    buildVolumeMm: [number, number, number];
  } | null;
  /** This part's own real, weight-based shipping estimate from
   *  calculatePrice() (money.py's compute_shipping_price on the backend) —
   *  added 2026-09-18 so InternalQuoteBuilder.tsx can use the real
   *  per-part number instead of a hardcoded flat rate. */
  shippingPrice?: number;
  /** Automatic supports: whether this slice needed any, and what they add. */
  supportsRequired?: boolean;
  supportGrams?: number;
  supportTimeSeconds?: number;
  engineSnapshotJson?: unknown;
  engineVersion?: string;
  /** A unit price staff typed (overrideItemPrice), not one from a slice. */
  overridePrice?: number;
}

// Slicer output — same shape as the customer portal's SlicerData (both are
// either real slicer-service results or an instant client-side estimate
// before one is available); kept as a named re-export so existing internal
// code doesn't need to change its imports.
export type SlicerOutput = SlicerData;

// Internal quote item
export interface InternalQuoteItem {
  id: string;
  file: AnalyzedFile;
  config: InternalJobItemConfig;
  pricing: InternalPricing;
  slicerOutput?: SlicerOutput;
  /** Why automatic pricing failed (e.g. too complex to slice): staff enter a price. */
  pricingError?: string;
  /** The settings the current price was made with (pricingConfigKey): Calculate
   *  re-prices a part only when they have changed. */
  pricedConfigKey?: string;
  isDuplicate?: boolean;
  duplicateOf?: string;
  addedAt: Date;
  cannotPrint?: boolean;
  cannotPrintReason?: string;
  previousPricing?: InternalPricing;
  previousPricingError?: string;
}

// Custom line item (design fee, rush fee, etc.)
export interface CustomLineItem {
  id: string;
  description: string;
  category: 'design' | 'assembly' | 'finishing' | 'shipping' | 'rush' | 'other';
  quantity: number;
  unitPrice: number;
  totalPrice: number;
}

// Quote revision
export interface QuoteRevision {
  id: string;
  version: number;
  changes: string;
  createdBy: string;
  createdAt: Date;
  snapshot?: {
    items: InternalQuoteItem[];
    customLineItems: CustomLineItem[];
    subtotal: number;
    discount: number;
    total: number;
  };
}

// Customer assignment for internal quotes
export interface CustomerAssignment {
  name: string;
  company?: string;
  email: string;
  phone?: string;
  existingCustomerId?: string;
}

// Internal quote
export interface InternalQuote {
  id: string;
  quoteNumber: string;
  // The customer order this quote was opened for, if any: the builder never
  // shows or saves it against another order.
  sourceOrderId?: string;
  status: InternalQuoteStatus;
  customer: CustomerAssignment;
  items: InternalQuoteItem[];
  customLineItems: CustomLineItem[];
  // Pricing
  subtotal: number;
  discount: number;
  discountPercent: number;
  discountReason?: string;
  tax: number;
  total: number;
  margin: number;
  marginPercent: number;
  /** Parts priced by hand: outside the cost breakdown and the margin */
  handPricedTotal?: number;
  // Notes
  internalNotes?: string;
  customerNotes?: string;
  // Metadata
  createdBy: string;
  createdAt: Date;
  updatedAt: Date;
  validUntil: Date;
  revisions: QuoteRevision[];
  // Actions
  sentAt?: Date;
  approvedAt?: Date;
  approvedBy?: string;
}

// Internal order (for tracking)
export interface InternalOrder {
  id: string;
  orderNumber: string;
  quoteId?: string;
  customer: CustomerAssignment;
  items: InternalQuoteItem[];
  status: 'pending' | 'in_production' | 'quality_check' | 'ready' | 'shipped' | 'delivered';
  total: number;
  placedAt: Date;
  dueDate?: Date;
  assignedTo?: string;
  productionNotes?: string;
}

// Machine option (internal only) — H2 reconciliation, 2026-08-03: was PrinterOption
export interface MachineOption {
  id: string;
  name: string;
  model: string;
  buildVolume: [number, number, number];
  nozzleDiameter: number;
  costPerHour: number;
  /** One process family per machine, e.g. "fdm" | "sla" | "sls" — see apps/frontend/src/config/processFamilies.ts */
  family: string;
  /** FK to the Process row this machine belongs to (H2) */
  processId: string;
  isAvailable: boolean;
  /** Real apps/slicer-service printer definition id ("julia_250" /
   * "volterra_300_alf" / "twin_dragon_600") — without this, every real
   * slice for this machine silently falls back to julia_250's definition
   * regardless of which machine was actually selected. */
  slicerPrinterId?: string;
  qualityDirName?: string;
  heatedChamber?: boolean;
  maxNozzleTempC?: number;
}

export interface MachineMaterial {
  id: string;
  machineId: string;
  materialId: string;
  costPerHourOverride: number | null;
  isActive: boolean;
  machine?: { id: string; name: string };
  material?: { id: string; name: string };
}

// Process option (internal only)
export interface ProcessOption {
  id: string;
  name: string;
  description?: string;
  /** The physics/cost model this process uses, e.g. "fdm" | "sla" | "sls" — see apps/frontend/src/config/processFamilies.ts */
  family: string;
  baseMultiplier: number;
  isActive: boolean;
}

// Raw order line-item shape as returned by the backend's
// /api/customers/orders/* endpoints (GET /all, GET /:id) — shared by
// InternalOrdersList, InternalDashboard, and InternalOrderDetail so all
// three read the same fields instead of each declaring its own `any[]`.
export interface DfmFinding {
  check: string;
  severity: 'fail' | 'warn' | 'info';
  text: string;
}

export interface OrderItem {
  id: string;
  quantity: number;
  unitPrice: number;
  totalPrice: number;
  fileName?: string;
  materialName?: string;
  color?: string;
  folderPath?: string;
  processName?: string;
  infillLabel?: string;
  precisionLabel?: string;
  /** The customer's orientation (degrees) from the priced quote line -- the
   * stored file is the as-uploaded mesh, so the viewer must apply this. */
  rotationXDeg?: number | null;
  rotationYDeg?: number | null;
  rotationZDeg?: number | null;
  /** Why this part needs our engineers (DFM verdict, no automatic price, ...) */
  reviewReason?: string | null;
  /** Whether staff marked this item as cannot be printed */
  cannotPrint?: boolean;
  /** Internal engineering/operator notes explaining review findings or why a model cannot be printed */
  operatorNotes?: string | null;
  /** What the automatic DFM check measured, worst first (services/dfm_findings.py). */
  dfmFindings?: DfmFinding[];
  /** The priced quote line this part came from (DFM verdict and score) */
  quoteLine?: { dfmVerdict?: string | null; dfmScore?: number | null } | null;
  jobItem?: {
    id: string;
    color?: string;
    quantity: number;
    unitPrice: number;
    totalPrice: number;
    material?: { name: string };
    file?: { originalName: string; url?: string };
    infillOption?: { percent: number };
    processName?: string;
  };
}
