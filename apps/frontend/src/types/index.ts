// Core domain types for Fracktal OPS
//
// Note: this file previously also defined Material/Process/Infill/Precision/
// Printer/SlicerOutput/Quote/UploadedFile/DashboardStats, but those were only
// ever consumed by dead code (store/quoteStore.ts, lib/mockData.ts,
// components/dashboard/RecentQuotesTable.tsx — all deleted). The live
// equivalents of those domain types live in types/customer.ts and
// types/internal.ts, scoped to the portal that actually uses them.

export interface PricingBreakdown {
  quoteLineId?: string;
  dfmVerdict?: string;
  dfmScore?: number;
  material_cost: number;
  machineTime_price: number;
  support_cost: number;
  post_processing_cost: number;
  /** Staff-only (internal/admin JWT) — the backend sends null to any
   *  customer/guest/anonymous caller, regardless of what a component
   *  chooses to render, since margin is the shop's own markup. */
  margin_price: number | null;
  marginPercent: number | null;
  unit_price: number;
  total_price: number;
  shipping_price: number;
  calculatedPrice: number;
  engineSnapshotJson?: any;
  engineVersion?: string | null;
  minimumApplied: boolean;
  /** Supports are automatic: 'auto' = generated only where an overhang
   *  needs them; 'off' = staff chose to print without. supportsRequired says
   *  whether this slice needed any; support_cost is their price. */
  supportMode?: 'auto' | 'off';
  supportsRequired?: boolean;
  supportGrams?: number;
  supportTimeSeconds?: number;
  /** Additional charges from the pricing engine */
  charges?: Array<{
    key: string;
    label: string;
    description?: string;
    amount: number;
  }>;
  fitReport?: Array<{
    check: string;
    action: string;
    severity: number;
    threshold?: number;
    code?: string;
    message?: string;
  }>;
  /** Which real machine this price is actually based on (auto-selected by
   *  build-volume fit + material temperature compatibility, or an
   *  explicit pick from the internal quote builder). Staff-only, same as
   *  margin above — null for any customer/guest/anonymous caller. */
  resolvedMachine?: {
    id: string;
    name: string;
    buildVolumeMm: [number, number, number];
  } | null;
  /** This request's own real slice (single-slice architecture, 2026-08-08).
   *  Genuinely untyped on the backend (PriceResponse.geometry/.slicer are
   *  declared as a bare `Optional[dict]` in pricing.py, not reusing that
   *  same file's own GeometryInput/SlicerInput models) — `unknown` here is
   *  the honest type, not a placeholder for one not yet written. Narrowing
   *  this to SlicerAnalysisResult's shape would be a real fix, but needs
   *  verifying field-for-field first (e.g. geometryHash) since a mismatch
   *  would silently drop response fields once the backend actually adopts
   *  a typed model — tracked as a follow-up, not done speculatively here. */
  geometry?: Record<string, unknown> | null;
  slicer?: Record<string, unknown> | null;
}

/** Shape returned by the slicer-service /analyze endpoint */
export interface SlicerAnalysisResult {
  cached?: boolean;
  geometry: {
    volumeMm3: number;
    surfaceAreaMm2: number;
    boundingBox: number[];
    triangleCount: number;
    isManifold: boolean;
    geometryHash?: string;
  };
  slicer: {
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
  };
}
