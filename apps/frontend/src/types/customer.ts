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
<<<<<<< HEAD
  rawFile?: File;
}

export interface SlicerData {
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
=======
>>>>>>> 0e844a61 (first commit)
}

export interface AnalyzedFile extends UploadedFile {
  geometryHash: string;
  volumeMm3: number;
  surfaceAreaMm2: number;
  boundingBox: [number, number, number]; // [x, y, z] in mm
  triangleCount: number;
  isManifold: boolean;
  analysisStatus: 'pending' | 'analyzing' | 'ready' | 'error';
  analysisError?: string;
<<<<<<< HEAD
  slicer?: SlicerData;
  dfm?: import('@/lib/api').DFMAnalysisResult;
=======
>>>>>>> 0e844a61 (first commit)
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
<<<<<<< HEAD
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
=======
  precisionId: string;
  quantity: number;
>>>>>>> 0e844a61 (first commit)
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
}

// Job item
export interface JobItem {
  id: string;
  file: AnalyzedFile;
  config: JobItemConfig;
  pricing?: MockPricing;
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
<<<<<<< HEAD
  name?: string;
=======
>>>>>>> 0e844a61 (first commit)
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
<<<<<<< HEAD
export type OrderStatus =
  | 'placed'
  | 'review_pending'
  | 'awaiting_payment'
  | 'in_production'
=======
export type OrderStatus = 
  | 'placed' 
  | 'review_pending' 
  | 'awaiting_payment' 
  | 'in_production' 
>>>>>>> 0e844a61 (first commit)
  | 'completed'
  | 'cancelled';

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
<<<<<<< HEAD
  density?: number;
  // Per-material pricing overrides — omitted/undefined falls back to the backend's global defaults
  marginPercent?: number;
  pricePerArea?: number;
  startupCostBase?: number;
  printerCostPerHour?: number;
=======
>>>>>>> 0e844a61 (first commit)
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
