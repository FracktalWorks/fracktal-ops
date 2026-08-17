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
  minimumApplied: boolean;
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
  }>;
  /** Sum of all additional charges */
  totalCharges?: number;
  /** Which real machine this price is actually based on (auto-selected by
   *  build-volume fit + material temperature compatibility, or an
   *  explicit pick from the internal quote builder). Staff-only, same as
   *  margin above — null for any customer/guest/anonymous caller. */
  resolvedMachine?: {
    id: string;
    name: string;
    buildVolumeMm: [number, number, number];
  } | null;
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
