// ===========================================
// INTERNAL PORTAL TYPES
// ===========================================

<<<<<<< HEAD
import type { AnalyzedFile, CustomerInfo, SlicerData } from './customer';
=======
import type { AnalyzedFile, CustomerInfo } from './customer';
>>>>>>> 0e844a61 (first commit)

// Internal quote status
export type InternalQuoteStatus = 
  | 'draft' 
  | 'pending_review' 
  | 'approved' 
  | 'sent' 
  | 'accepted' 
  | 'rejected' 
  | 'expired';

// Internal job item config (power mode - includes printer, support, etc.)
export interface InternalJobItemConfig {
  materialId: string;
  color: string;
  infillPercent: number;
  precisionId: string;
  quantity: number;
  // Internal-only fields
  printerId?: string;
  processId?: string;
  supportType?: 'none' | 'normal' | 'tree' | 'organic';
  supportDensity?: number;
  wallThickness?: number;
  topBottomLayers?: number;
  internalNotes?: string;
}

// Internal pricing with overrides
export interface InternalPricing {
<<<<<<< HEAD
  /** Flat margin amount used by newer internal UI; margin_price kept for the pricing-engine shape */
  margin?: number;
=======
>>>>>>> 0e844a61 (first commit)
  calculatedPrice: number;
  overridePrice?: number;
  finalPrice: number;
  breakdown: {
<<<<<<< HEAD
    material_cost: number;
    machineTime_price: number;
    support_cost: number;
    labor_cost: number;
  };
  margin_price: number;
  marginPercent: number;
}

// Slicer output — same shape as the customer portal's SlicerData (both are
// either real slicer-service results or an instant client-side estimate
// before one is available); kept as a named re-export so existing internal
// code doesn't need to change its imports.
export type SlicerOutput = SlicerData;
=======
    materialCost: number;
    machineTimeCost: number;
    supportCost: number;
    laborCost: number;
    overheadCost: number;
  };
  margin: number;
  marginPercent: number;
}

// Mock slicer output
export interface SlicerOutput {
  printTimeSeconds: number;
  filamentGrams: number;
  filamentMeters: number;
  layers: number;
  supportVolumeMm3: number;
  infillVolumeMm3: number;
  shellVolumeMm3: number;
}
>>>>>>> 0e844a61 (first commit)

// Internal quote item
export interface InternalQuoteItem {
  id: string;
  file: AnalyzedFile;
  config: InternalJobItemConfig;
  pricing: InternalPricing;
  slicerOutput?: SlicerOutput;
  isDuplicate?: boolean;
  duplicateOf?: string;
  addedAt: Date;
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

// Printer option (internal only)
export interface PrinterOption {
  id: string;
  name: string;
  model: string;
  buildVolume: [number, number, number];
  nozzleDiameter: number;
  costPerHour: number;
  isAvailable: boolean;
}

// Process option (internal only)
export interface ProcessOption {
  id: string;
  name: string;
  description?: string;
  baseMultiplier: number;
}
