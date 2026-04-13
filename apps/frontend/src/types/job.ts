// Job & Cart types for the new UX flow

import type { Material, Process, Infill, Precision, Printer, PricingBreakdown, SlicerOutput } from './index';

// Status types
export type JobItemStatus = 'uploading' | 'uploaded' | 'analyzing' | 'configured' | 'slicing' | 'priced' | 'error';
export type JobStatus = 'draft' | 'configuring' | 'ready' | 'submitted' | 'processing' | 'completed';
export type OrderStatus = 'pending' | 'confirmed' | 'in_production' | 'shipped' | 'delivered' | 'cancelled';
export type QuoteStatus = 'draft' | 'pending_review' | 'approved' | 'sent' | 'accepted' | 'rejected' | 'expired';

// File with geometry analysis
export interface UploadedFileWithAnalysis {
  id: string;
  name: string;
  size: number;
  type: string;
  url: string;
  geometryHash?: string;
  // Client-side rough estimates
  volumeMm3?: number;
  surfaceAreaMm2?: number;
  boundingBox?: [number, number, number];
  triangleCount?: number;
  isManifold?: boolean;
}

// Configuration for a single part
export interface JobItemConfig {
  materialId: string | null;
  processId: string | null;
  infillId: string | null;
  precisionId: string | null;
  printerId: string | null;
  quantity: number;
  // Post-processing options
  postProcessing: {
    smoothing: boolean;
    painting: boolean;
    assembly: boolean;
    customColor?: string;
  };
  notes: string;
}

// A single item in a job (one file with its config)
export interface JobItem {
  id: string;
  file: UploadedFileWithAnalysis;
  config: JobItemConfig;
  status: JobItemStatus;
  // Mock slicer output (will be real later)
  slicerOutput?: SlicerOutput;
  // Mock pricing (will be real later)
  pricing?: PricingBreakdown;
  // For internal use
  internalNotes?: string;
  priceOverride?: number;
  createdAt: string;
  updatedAt: string;
}

// A job is a collection of items being configured
export interface Job {
  id: string;
  items: JobItem[];
  status: JobStatus;
  createdAt: string;
  updatedAt: string;
}

// Cart item (job item ready for checkout)
export interface CartItem {
  jobItemId: string;
  jobItem: JobItem;
  quantity: number;
  unitPrice: number;
  totalPrice: number;
}

// Customer info for checkout
export interface CustomerInfo {
  name: string;
  company: string;
  email: string;
  phone: string;
  poNumber?: string;
  address: {
    line1: string;
    line2?: string;
    city: string;
    state: string;
    postalCode: string;
    country: string;
  };
}

// Delivery options
export type DeliveryMethod = 'standard' | 'express' | 'pickup';

export interface DeliveryInfo {
  method: DeliveryMethod;
  estimatedDays: number;
  cost: number;
}

// Order (after checkout)
export interface Order {
  id: string;
  orderNumber: string;
  customer: CustomerInfo;
  items: CartItem[];
  delivery: DeliveryInfo;
  subtotal: number;
  deliveryCost: number;
  tax: number;
  total: number;
  status: OrderStatus;
  paymentStatus: 'pending' | 'paid' | 'failed';
  createdAt: string;
  updatedAt: string;
}

// Internal quote (for sales/BD team)
export interface InternalQuote {
  id: string;
  quoteNumber: string;
  // Customer
  customerId?: string;
  customerName: string;
  customerEmail: string;
  customerCompany?: string;
  // Items
  items: JobItem[];
  // Custom line items (non-printing services)
  customLineItems: CustomLineItem[];
  // Pricing
  subtotal: number;
  discount: number;
  discountReason?: string;
  tax: number;
  total: number;
  // Metadata
  createdBy: string;
  assignedTo?: string;
  status: QuoteStatus;
  validUntil: string;
  // Notes
  internalNotes: string;
  customerNotes: string;
  revisionHistory: QuoteRevision[];
  // Timestamps
  createdAt: string;
  updatedAt: string;
  sentAt?: string;
}

export interface CustomLineItem {
  id: string;
  description: string;
  quantity: number;
  unitPrice: number;
  totalPrice: number;
  category: 'design' | 'assembly' | 'finishing' | 'shipping' | 'other';
}

export interface QuoteRevision {
  id: string;
  version: number;
  changes: string;
  createdBy: string;
  createdAt: string;
}

// Internal overrides for pricing
export interface InternalOverrides {
  materialCostOverride?: number;
  machineCostOverride?: number;
  marginOverride?: number;
  totalOverride?: number;
  reason?: string;
}

// Debug info for internal view
export interface PricingDebug {
  equation: string;
  variables: Record<string, number>;
  steps: Array<{
    name: string;
    formula: string;
    result: number;
  }>;
}
