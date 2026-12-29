// ===========================================
// CUSTOMER PORTAL TYPES
// ===========================================

// File upload types
export interface UploadedFile {
  id: string;
  name: string;
  size: number;
  type: string;
  url: string;
  uploadedAt: Date;
  rawFile?: File;
}

export interface SlicerData {
  /** Rough figures made up before a real slice (internalQuoteStore's
   *  generateMockSlicerOutput). Never shown as measurements. */
  estimate?: boolean;
  printTimeSeconds: number;
  filamentGrams: number;
  filamentMeters: number;
  /** Density-independent extruded volume — pricing recomputes mass per material from this */
  filamentVolumeMm3?: number;
  massGrams: number;
  layers: number;
  supportVolumeMm3: number;
  infillVolumeMm3: number;
  shellVolumeMm3: number;
  /**
   * Per-TYPE time breakdown derived from G-code distance/modal-feedrate
   * (wall/shell, infill, support, skirt+brim). Optional — plumbing for a
   * future pricing refinement, not yet consumed by the cost formula.
   */
  wallTimeS?: number;
  infillTimeS?: number;
  supportTimeS?: number;
  skirtTimeS?: number;
}

export type AnalysisStatus =
  | 'pending'
  | 'analyzing'
  | 'ready'
  | 'error'
  | 'needs_recalculation'
  | 'needs_review';

export interface AnalysisIssue {
  code: string;
  message: string;
  requiresManualReview: boolean;
  triangleCount?: number;
  limit?: number;
}

export interface AnalyzedFile extends UploadedFile {
  geometryHash: string;
  volumeMm3: number;
  surfaceAreaMm2: number;
  boundingBox: [number, number, number]; // [x, y, z] in mm
  triangleCount: number;
  isManifold: boolean;
  analysisStatus: AnalysisStatus;
  analysisError?: string;
  analysisIssue?: AnalysisIssue;
  slicer?: SlicerData;
  dfm?: import('@/lib/api').DFMAnalysisResult;
}

// Unit types for dimension display
export type UnitType = 'mm' | 'cm' | 'in' | 'ft' | 'm';

// Viewer state for 3D model
export interface ViewerState {
  units: UnitType;
  lastOrientation: string;
  isWireframe: boolean;
}

// Job configuration (customer-facing - simplified)
export interface JobItemConfig {
  materialId: string;
  color: string;
  infillPercent: number;
  infillOptionId: string | null;   // UUID from infill_options (null = custom)
  precisionId: string;
  precisionOptionId: string | null; // UUID from precision_options
  quantity: number;
  /** Application category selected by the user (e.g. 'prototype') */
  applicationCategoryId: string | null;
  /** Sub-application selected inside the category */
  subApplicationId: string | null;
  /** Process keyword resolved from the sub-application (e.g. 'FDM', 'SLS') */
  selectedProcessKey: string | null;
  fileUrl?: string;
  /** DFM auto-orient rotation the customer has applied (or manually set),
   *  in degrees — undefined means "as uploaded, no rotation." Persisted
   *  here (not just local component state) so ANY recalculation trigger
   *  — not only InlinePartCard's own "Calculate"/"Recalculate" button —
   *  carries it through to the real slice. Previously lived only in
   *  InlinePartCard.tsx's local React state, invisible to
   *  customerJobStore.ts's own calculateRealPricing() path (fired by
   *  every other config change — material/infill/precision/quantity),
   *  which silently re-sliced the as-uploaded orientation every time,
   *  even while the UI still showed "Applied [X°, Y°, Z°]" (found
   *  2026-08-10).
   */
  rotationXDeg?: number;
  rotationYDeg?: number;
  rotationZDeg?: number;
  /** @deprecated Supports are automatic; kept so saved configs still parse. */
  supportEnabled?: boolean;
}

// Mock pricing result
export interface MockPricing {
  unitPrice: number;
  totalPrice: number;
  breakdown: {
    materialCost: number;
    printingCost: number;
    finishingCost: number;
  };
  estimatedDays: number;
  quoteLineId?: string;
  /** Real, material-aware DFM verdict from the /pricing/calculate response
   *  that produced this price (pass/warn/surcharge/consult/block) — the
   *  same source InlinePartCard's own Confirm button gates on. Distinct
   *  from (and supersedes, once present) the stale upload-time score at
   *  `JobItem.file.dfm.printability_score`, computed once before any
   *  material was selected and never refreshed. */
  dfmVerdict?: string;
  /** 0-100 scaled DFM score from the same real Calculate-time response. */
  dfmScore?: number;
}

// Job item
export interface JobItem {
  id: string;
  file: AnalyzedFile;
  config: JobItemConfig;
  pricing?: MockPricing;
  /** The total this part was last priced at, kept after a change made that
   *  price stale (shown as "Previous price ... recalculate", never ordered). */
  previousTotalPrice?: number;
  viewer: ViewerState;
  revision: number;
  existsInLibrary: boolean;
  comments?: string;
  addedAt: Date;
}

// Job status
export type JobStatus = 'draft' | 'configuring' | 'ready' | 'ordered';

// Job
export interface Job {
  id: string;
  name?: string;
  status: JobStatus;
  items: JobItem[];
  createdAt: Date;
  updatedAt: Date;
}

// Cart item (extends job item with cart-specific data)
export interface CartItem {
  jobItemId: string;
  jobItem: JobItem;
  quantity: number;
  unitPrice: number;
  totalPrice: number;
  addedToCartAt: Date;
}

// Checkout info
export interface CheckoutInfo {
  customer: CustomerInfo;
  delivery: DeliveryInfo;
  payment: PaymentInfo;
  notes: string;
}

export interface CustomerInfo {
  fullName: string;
  company?: string;
  email: string;
  phone: string;
}

export interface DeliveryInfo {
  method: 'pickup' | 'courier';
  address?: {
    line1: string;
    line2?: string;
    city: string;
    state: string;
    postalCode: string;
    country: string;
  };
}

export interface PaymentInfo {
  method: 'bank_transfer' | 'upi' | 'card' | 'pay_later';
}

// Order
// Matches the real backend OrderStatus enum (schema.prisma) -- this type
// previously declared values (review_pending/awaiting_payment/completed)
// that never existed on the backend, and was missing several real ones
// (confirmed/quality_check/ready/shipped/delivered/pending_payment/paid/
// refunded). Found live 2026-08-19: OrderPage.tsx's progress tracker used
// this same wrong list, so it rendered as "nothing reached" for most real
// orders.
export type OrderStatus =
  | 'pending_payment'
  | 'paid'
  | 'model_confirmed' // customer confirmed the configuration (pre-checkout)
  | 'placed'
  | 'quote_approved' // customer approved a staff quote
  | 'confirmed' // staff confirmed the order
  | 'in_production'
  | 'quality_check'
  | 'ready'
  | 'shipped'
  | 'delivered'
  | 'cancelled'
  | 'refunded';

export interface Order {
  id: string;
  orderNumber: string;
  items: CartItem[];
  customer: CustomerInfo;
  delivery: DeliveryInfo;
  payment: PaymentInfo;
  notes: string;
  status: OrderStatus;
  subtotal: number;
  tax: number;
  deliveryCost: number;
  total: number;
  placedAt: Date;
  statusHistory: OrderStatusEvent[];
}

export interface OrderStatusEvent {
  status: OrderStatus;
  timestamp: Date;
  note?: string;
}

// Customer Quote (received from internal)
export type CustomerQuoteStatus = 'pending' | 'approved' | 'rejected' | 'expired';

export interface CustomerQuote {
  id: string;
  quoteNumber: string;
  items: QuoteLineItem[];
  subtotal: number;
  discount: number;
  tax: number;
  total: number;
  validUntil: Date;
  status: CustomerQuoteStatus;
  createdAt: Date;
  notes?: string;
}

export interface QuoteLineItem {
  id: string;
  description: string;
  fileName?: string;
  quantity: number;
  unitPrice: number;
  totalPrice: number;
}

// Config options (for selectors)
export interface MaterialOption {
  id: string;
  name: string;
  colors: string[];
  pricePerGram: number;
  description?: string;
  density?: number;
  /** One process family per material, e.g. "fdm" | "sla" | "sls" — see apps/frontend/src/config/processFamilies.ts */
  family: string;
  /** Staff see inactive materials too (materials.py); customers only active ones. */
  isActive?: boolean;
  // Per-material pricing overrides — omitted/undefined falls back to the backend's global defaults
  marginPercent?: number;
  pricePerArea?: number;
  startupCostBase?: number;
  /** null clears it on save (back to each machine's rate). */
  machineCostPerHour?: number | null;
  // Real apps/slicer-service/profiles/materials/*.xml.fdm_material key
  // (e.g. "cf-nylon", "tpu85a") — NOT the same string as `name` for every
  // row (materials.py's normalize_key() only lowercases/hyphenates, it
  // doesn't know "Carbon Fiber" means "cf-nylon"). Use this, not `name`,
  // wherever a real slice needs to resolve the material's actual physics —
  // sending `name` instead silently falls back to PLA defaults for any
  // material whose display name doesn't happen to match its real key.
  slicerMaterialKey?: string;
}

export interface InfillOption {
  id: string;
  name: string;
  percent: number;
  description?: string;
}

export interface PrecisionOption {
  id: string;
  name: string;
  layerHeight: number;
  description?: string;
}
