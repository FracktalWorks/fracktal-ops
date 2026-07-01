import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { useAdminStore } from './adminStore';
import type { 
  Job, 
  JobItem, 
  JobItemConfig, 
  CartItem, 
  Order, 
  CustomerInfo, 
  DeliveryInfo,
  UploadedFileWithAnalysis,
  InternalQuote,
  InternalOverrides,
  CustomLineItem
} from '@/types/job';
import type { PricingBreakdown, SlicerOutput } from '@/types';

// Default config for new job items
const defaultConfig: JobItemConfig = {
  materialId: null,
  processId: null,
  infillId: null,
  precisionId: null,
  printerId: null,
  quantity: 1,
  postProcessing: {
    smoothing: false,
    painting: false,
    assembly: false,
  },
  notes: '',
};

// Mock pricing calculation (will be replaced with real API)
function mockCalculatePrice(item: JobItem): PricingBreakdown {
  const volumeCm3 = (item.file.volumeMm3 || 5000) / 1000;
  const material = useAdminStore.getState().materials.find((m) => m.id === item.config.materialId);
  const density = material?.density ?? 1.24;
  const pricePerGram = material?.pricePerGram ?? 8;
  const quantityDiscount = item.config.quantity >= 10 ? 0.9 : 1;

  const safeInfill = 20; 
  const infillFactor = 0.2 + (safeInfill / 100) * 0.8;
  const massGrams = volumeCm3 * density * infillFactor;
  
  const materialCost = massGrams * pricePerGram * item.config.quantity;
  
  const printTimeHours = volumeCm3 * 0.12 * (0.5 + safeInfill / 200);
  const machineTimeCost = printTimeHours * 100 * item.config.quantity;
  
  const supportCost = 10 * item.config.quantity;
  const startupCost = 18;
  
  const subtotal = materialCost + machineTimeCost + supportCost + startupCost;
  const margin = subtotal * 0.25;
  const totalPrice = Math.max(100 * item.config.quantity, (subtotal + margin) * quantityDiscount);
  const unitPrice = totalPrice / item.config.quantity;

  return {
    material_cost:    materialCost,
    machineTime_price: machineTimeCost,
    support_cost:     supportCost,
    labor_cost:       startupCost,
    margin_price:     margin,
    marginPercent:    25,
    unit_price:       unitPrice,
    total_price:      totalPrice,
    shipping_price:   0,
    calculatedPrice:  unitPrice,
    minimumApplied:   false,
  };
}

// Mock slicer output
function mockSlicerOutput(file: UploadedFileWithAnalysis, materialId?: string | null): SlicerOutput {
  const volume = file.volumeMm3 || 5000;
  const volumeCm3 = volume / 1000;
  const material = materialId ? useAdminStore.getState().materials.find((m) => m.id === materialId) : null;
  const density = material?.density ?? 1.24;

  return {
    printTimeSeconds: Math.round(volumeCm3 * 180 + 1800),
    filamentGrams: Math.round(volumeCm3 * density),
    supportVolumeMm3: volume * 0.15,
    layers: Math.round((file.boundingBox?.[2] || 50) / 0.2),
    boundingBox: file.boundingBox || [50, 50, 50],
    volumeMm3: volume,
    surfaceAreaMm2: file.surfaceAreaMm2 || 2000,
    convexHullVolumeMm3: volume * 1.2,
  };
}

interface JobStore {
  // Current job being built
  currentJob: Job | null;
  
  // Cart items ready for checkout
  cart: CartItem[];
  
  // Customer info for checkout
  customerInfo: CustomerInfo | null;
  deliveryInfo: DeliveryInfo | null;
  
  // Completed orders
  orders: Order[];
  
  // Internal quotes (for sales team)
  internalQuotes: InternalQuote[];
  currentInternalQuote: InternalQuote | null;
  
  // Actions - Job Management
  createJob: () => void;
  addFilesToJob: (files: UploadedFileWithAnalysis[]) => void;
  removeItemFromJob: (itemId: string) => void;
  updateItemConfig: (itemId: string, config: Partial<JobItemConfig>) => void;
  updateItemStatus: (itemId: string, status: JobItem['status']) => void;
  calculateItemPricing: (itemId: string) => void;
  clearJob: () => void;
  
  // Actions - Cart
  addToCart: (itemIds: string[]) => void;
  removeFromCart: (itemId: string) => void;
  updateCartQuantity: (itemId: string, quantity: number) => void;
  clearCart: () => void;
  getCartTotal: () => number;
  
  // Actions - Checkout
  setCustomerInfo: (info: CustomerInfo) => void;
  setDeliveryInfo: (info: DeliveryInfo) => void;
  placeOrder: () => Order | null;
  
  // Actions - Internal Quotes
  createInternalQuote: () => void;
  updateInternalQuote: (updates: Partial<InternalQuote>) => void;
  addCustomLineItem: (item: Omit<CustomLineItem, 'id'>) => void;
  removeCustomLineItem: (itemId: string) => void;
  applyOverride: (itemId: string, overrides: InternalOverrides) => void;
  approveQuote: (quoteId: string) => void;
  sendQuoteToCustomer: (quoteId: string) => void;
}

export const useJobStore = create<JobStore>()(
  persist(
    (set, get) => ({
      currentJob: null,
      cart: [],
      customerInfo: null,
      deliveryInfo: null,
      orders: [],
      internalQuotes: [],
      currentInternalQuote: null,

      // Job Management
      createJob: () => {
        const newJob: Job = {
          id: crypto.randomUUID(),
          items: [],
          status: 'draft',
          createdAt: new Date().toISOString(),
          updatedAt: new Date().toISOString(),
        };
        set({ currentJob: newJob });
      },

      addFilesToJob: (files) => {
        set((state) => {
          if (!state.currentJob) {
            // Auto-create job if none exists
            const newJob: Job = {
              id: crypto.randomUUID(),
              items: [],
              status: 'draft',
              createdAt: new Date().toISOString(),
              updatedAt: new Date().toISOString(),
            };
            state.currentJob = newJob;
          }

          const newItems: JobItem[] = files.map((file) => ({
            id: crypto.randomUUID(),
            file,
            config: { ...defaultConfig },
            status: 'uploaded',
            createdAt: new Date().toISOString(),
            updatedAt: new Date().toISOString(),
          }));

          return {
            currentJob: {
              ...state.currentJob!,
              items: [...state.currentJob!.items, ...newItems],
              status: 'configuring',
              updatedAt: new Date().toISOString(),
            },
          };
        });
      },

      removeItemFromJob: (itemId) => {
        set((state) => {
          if (!state.currentJob) return state;
          return {
            currentJob: {
              ...state.currentJob,
              items: state.currentJob.items.filter((item) => item.id !== itemId),
              updatedAt: new Date().toISOString(),
            },
          };
        });
      },

      updateItemConfig: (itemId, config) => {
        set((state) => {
          if (!state.currentJob) return state;
          return {
            currentJob: {
              ...state.currentJob,
              items: state.currentJob.items.map((item) =>
                item.id === itemId
                  ? {
                      ...item,
                      config: { ...item.config, ...config },
                      status: 'configured',
                      updatedAt: new Date().toISOString(),
                    }
                  : item
              ),
              updatedAt: new Date().toISOString(),
            },
          };
        });
      },

      updateItemStatus: (itemId, status) => {
        set((state) => {
          if (!state.currentJob) return state;
          return {
            currentJob: {
              ...state.currentJob,
              items: state.currentJob.items.map((item) =>
                item.id === itemId
                  ? { ...item, status, updatedAt: new Date().toISOString() }
                  : item
              ),
              updatedAt: new Date().toISOString(),
            },
          };
        });
      },

      calculateItemPricing: (itemId) => {
        set((state) => {
          if (!state.currentJob) return state;
          return {
            currentJob: {
              ...state.currentJob,
              items: state.currentJob.items.map((item) => {
                if (item.id !== itemId) return item;
                const slicerOutput = mockSlicerOutput(item.file, item.config.materialId);
                const pricing = mockCalculatePrice({ ...item, slicerOutput });
                return {
                  ...item,
                  slicerOutput,
                  pricing,
                  status: 'priced',
                  updatedAt: new Date().toISOString(),
                };
              }),
              updatedAt: new Date().toISOString(),
            },
          };
        });
      },

      clearJob: () => {
        set({ currentJob: null });
      },

      // Cart
      addToCart: (itemIds) => {
        set((state) => {
          if (!state.currentJob) return state;
          const newCartItems: CartItem[] = itemIds
            .map((id) => state.currentJob!.items.find((item) => item.id === id))
            .filter((item): item is JobItem => !!item && !!item.pricing)
            .map((item) => ({
              jobItemId: item.id,
              jobItem: item,
              quantity: item.config.quantity,
              unitPrice: item.pricing!.unitPrice,
              totalPrice: item.pricing!.totalPrice,
            }));

          return {
            cart: [...state.cart, ...newCartItems],
          };
        });
      },

      removeFromCart: (itemId) => {
        set((state) => ({
          cart: state.cart.filter((item) => item.jobItemId !== itemId),
        }));
      },

      updateCartQuantity: (itemId, quantity) => {
        set((state) => ({
          cart: state.cart.map((item) =>
            item.jobItemId === itemId
              ? {
                  ...item,
                  quantity,
                  totalPrice: item.unitPrice * quantity,
                }
              : item
          ),
        }));
      },

      clearCart: () => {
        set({ cart: [] });
      },

      getCartTotal: () => {
        const state = get();
        return state.cart.reduce((sum, item) => sum + item.totalPrice, 0);
      },

      // Checkout
      setCustomerInfo: (info) => {
        set({ customerInfo: info });
      },

      setDeliveryInfo: (info) => {
        set({ deliveryInfo: info });
      },

      placeOrder: () => {
        const state = get();
        if (!state.customerInfo || !state.deliveryInfo || state.cart.length === 0) {
          return null;
        }

        const subtotal = state.cart.reduce((sum, item) => sum + item.totalPrice, 0);
        const tax = subtotal * 0.18; // 18% GST
        const total = subtotal + state.deliveryInfo.cost + tax;

        const order: Order = {
          id: crypto.randomUUID(),
          orderNumber: `FW-${Date.now().toString(36).toUpperCase()}`,
          customer: state.customerInfo,
          items: state.cart,
          delivery: state.deliveryInfo,
          subtotal,
          deliveryCost: state.deliveryInfo.cost,
          tax,
          total,
          status: 'pending',
          paymentStatus: 'pending',
          createdAt: new Date().toISOString(),
          updatedAt: new Date().toISOString(),
        };

        set((state) => ({
          orders: [...state.orders, order],
          cart: [],
          currentJob: null,
          customerInfo: null,
          deliveryInfo: null,
        }));

        return order;
      },

      // Internal Quotes
      createInternalQuote: () => {
        const state = get();
        const quote: InternalQuote = {
          id: crypto.randomUUID(),
          quoteNumber: `Q-${Date.now().toString(36).toUpperCase()}`,
          customerName: '',
          customerEmail: '',
          items: state.currentJob?.items || [],
          customLineItems: [],
          subtotal: 0,
          discount: 0,
          tax: 0,
          total: 0,
          createdBy: 'Sales User', // Mock
          status: 'draft',
          validUntil: new Date(Date.now() + 30 * 24 * 60 * 60 * 1000).toISOString(), // 30 days
          internalNotes: '',
          customerNotes: '',
          revisionHistory: [],
          createdAt: new Date().toISOString(),
          updatedAt: new Date().toISOString(),
        };

        set({ currentInternalQuote: quote });
      },

      updateInternalQuote: (updates) => {
        set((state) => {
          if (!state.currentInternalQuote) return state;
          return {
            currentInternalQuote: {
              ...state.currentInternalQuote,
              ...updates,
              updatedAt: new Date().toISOString(),
            },
          };
        });
      },

      addCustomLineItem: (item) => {
        set((state) => {
          if (!state.currentInternalQuote) return state;
          const newItem: CustomLineItem = {
            ...item,
            id: crypto.randomUUID(),
          };
          return {
            currentInternalQuote: {
              ...state.currentInternalQuote,
              customLineItems: [...state.currentInternalQuote.customLineItems, newItem],
              updatedAt: new Date().toISOString(),
            },
          };
        });
      },

      removeCustomLineItem: (itemId) => {
        set((state) => {
          if (!state.currentInternalQuote) return state;
          return {
            currentInternalQuote: {
              ...state.currentInternalQuote,
              customLineItems: state.currentInternalQuote.customLineItems.filter(
                (item) => item.id !== itemId
              ),
              updatedAt: new Date().toISOString(),
            },
          };
        });
      },

      applyOverride: (itemId, overrides) => {
        set((state) => {
          if (!state.currentInternalQuote) return state;
          return {
            currentInternalQuote: {
              ...state.currentInternalQuote,
              items: state.currentInternalQuote.items.map((item) =>
                item.id === itemId
                  ? {
                      ...item,
                      priceOverride: overrides.totalOverride,
                      internalNotes: overrides.reason,
                      updatedAt: new Date().toISOString(),
                    }
                  : item
              ),
              updatedAt: new Date().toISOString(),
            },
          };
        });
      },

      approveQuote: (quoteId) => {
        set((state) => ({
          internalQuotes: state.internalQuotes.map((quote) =>
            quote.id === quoteId
              ? { ...quote, status: 'approved', updatedAt: new Date().toISOString() }
              : quote
          ),
        }));
      },

      sendQuoteToCustomer: (quoteId) => {
        set((state) => ({
          internalQuotes: state.internalQuotes.map((quote) =>
            quote.id === quoteId
              ? {
                  ...quote,
                  status: 'sent',
                  sentAt: new Date().toISOString(),
                  updatedAt: new Date().toISOString(),
                }
              : quote
          ),
        }));
      },
    }),
    {
      name: 'fracktal-job-store',
      partialize: (state) => ({
        currentJob: state.currentJob,
        cart: state.cart,
        orders: state.orders,
        internalQuotes: state.internalQuotes,
      }),
    }
  )
);
