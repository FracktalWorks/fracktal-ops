// Core domain types for Fracktal OPS

export interface Material {
  id: string;
  name: string;
  density: number;
  costPerKg: number;
  speedFactor: number;
  supportFactor: number;
  color: string;
  available: boolean;
}

export interface Process {
  id: string;
  name: string;
  description: string;
  parameters: Record<string, unknown>;
}

export interface Infill {
  id: string;
  name: string;
  percentage: number;
  description: string;
}

export interface Precision {
  id: string;
  name: string;
  layerHeight: number;
  description: string;
}

export interface Printer {
  id: string;
  name: string;
  costPerHour: number;
  nozzleDiameter: number;
  buildVolume: { x: number; y: number; z: number };
  available: boolean;
}

export interface SlicerOutput {
  printTimeSeconds: number;
  filamentGrams: number;
  supportVolumeMm3: number;
  layers: number;
  boundingBox: [number, number, number];
  volumeMm3: number;
  surfaceAreaMm2: number;
  convexHullVolumeMm3: number;
}

export interface PricingBreakdown {
  material_cost: number;
  machineTime_price: number;
  support_cost: number;
  labor_cost: number;
  margin_price: number;
  marginPercent: number;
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
  /** Sum of all additional charges */
  totalCharges?: number;
}

/** Shape returned by the slicer-service /analyze endpoint */
export interface SlicerAnalysisResult {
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
    massGrams: number;
    layers: number;
    supportVolumeMm3: number;
    infillVolumeMm3: number;
    shellVolumeMm3: number;
  };
}

export interface Quote {
  id: string;
  fileName: string;
  fileSize: number;
  createdAt: string;
  status: 'uploading' | 'slicing' | 'pricing' | 'ready' | 'error';
  material?: Material;
  process?: Process;
  infill?: Infill;
  precision?: Precision;
  printer?: Printer;
  quantity: number;
  slicerOutput?: SlicerOutput;
  pricing?: PricingBreakdown;
  debugVariables?: Record<string, number>;
}

export interface UploadedFile {
  id: string;
  name: string;
  size: number;
  type: string;
  url?: string;
  geometryHash?: string;
}

export interface DashboardStats {
  totalQuotes: number;
  quotesThisWeek: number;
  avgQuoteValue: number;
  conversionRate: number;
}
