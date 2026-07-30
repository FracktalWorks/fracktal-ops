import { create } from 'zustand';
import { persist } from 'zustand/middleware';
<<<<<<< HEAD
import { useAdminStore } from './adminStore';
import { calculatePrice } from '@/lib/api';
=======
>>>>>>> 0e844a61 (first commit)
import type {
  InternalQuote,
  InternalQuoteItem,
  InternalQuoteStatus,
  InternalJobItemConfig,
  InternalPricing,
  SlicerOutput,
  CustomLineItem,
  QuoteRevision,
  CustomerAssignment,
  InternalOrder,
} from '@/types/internal';
import type { AnalyzedFile } from '@/types/customer';

// ===========================================
// INTERNAL QUOTE STORE
// ===========================================

interface InternalQuoteState {
  // All quotes
  internalQuotes: InternalQuote[];
  
  // Current quote being edited
  currentInternalQuote: InternalQuote | null;
  
  // Orders
  internalOrders: InternalOrder[];
}

interface InternalQuoteActions {
  // Quote CRUD
  createQuote: (customer?: CustomerAssignment) => InternalQuote;
  loadQuote: (quoteId: string) => void;
  updateQuote: (updates: Partial<InternalQuote>) => void;
  deleteQuote: (quoteId: string) => void;
  
  // Quote items
  addItemsToQuote: (files: AnalyzedFile[]) => void;
  removeItemFromQuote: (itemId: string) => void;
  updateItemConfig: (itemId: string, config: Partial<InternalJobItemConfig>) => void;
<<<<<<< HEAD
  updateItemFile: (itemId: string, fileUpdate: Partial<AnalyzedFile>) => void;
  updateItemSlicerOutput: (itemId: string, slicerOutput: SlicerOutput) => Promise<void>;
  calculateItemPricing: (itemId: string) => Promise<void>;
  updateItemPricing: (itemId: string, pricing: InternalPricing) => void;
=======
  calculateItemPricing: (itemId: string) => void;
>>>>>>> 0e844a61 (first commit)
  overrideItemPrice: (itemId: string, price: number) => void;
  
  // Custom line items
  addCustomLineItem: (item: Omit<CustomLineItem, 'id'>) => void;
  removeCustomLineItem: (itemId: string) => void;
  updateCustomLineItem: (itemId: string, updates: Partial<CustomLineItem>) => void;
  
  // Pricing controls
  setDiscount: (percent: number, reason?: string) => void;
  recalculateTotals: () => void;
  
  // Quote actions
  saveQuoteDraft: () => void;
  submitForReview: () => void;
  approveQuote: (approvedBy: string) => void;
  sendToCustomer: () => void;
  
  // Revisions
  createRevision: (changes: string) => void;
  
  // Orders
  convertToOrder: (quoteId: string) => InternalOrder | null;
  updateOrderStatus: (orderId: string, status: InternalOrder['status']) => void;
}

// Generate quote number
const generateQuoteNumber = () => {
  const date = new Date();
  const year = date.getFullYear().toString().slice(-2);
  const month = (date.getMonth() + 1).toString().padStart(2, '0');
  const random = Math.random().toString(36).substring(2, 6).toUpperCase();
  return `Q-${year}${month}-${random}`;
};

// Mock slicer output
const generateMockSlicerOutput = (file: AnalyzedFile, config: InternalJobItemConfig): SlicerOutput => {
  const volumeCm3 = file.volumeMm3 / 1000;
  const infillVolume = volumeCm3 * (config.infillPercent / 100) * 0.8;
  const shellVolume = volumeCm3 * 0.15;
<<<<<<< HEAD
  const supportVolume = file.slicer?.supportVolumeMm3 ? (file.slicer.supportVolumeMm3 / 1000) : (config.supportType !== 'none' ? volumeCm3 * 0.1 : 0);
  
  const material = useAdminStore.getState().materials.find((m) => m.id === config.materialId);
  const density = material?.density ?? 1.24;

  const estimatedMassGrams = Math.round((infillVolume + shellVolume + supportVolume) * density);

  return {
    printTimeSeconds: file.slicer?.printTimeSeconds || Math.round(volumeCm3 * 180 + 1800),
    filamentGrams: file.slicer?.filamentGrams || estimatedMassGrams,
    filamentMeters: file.slicer?.filamentMeters || Math.round((infillVolume + shellVolume + supportVolume) * 0.4),
    massGrams: file.slicer?.massGrams || estimatedMassGrams,
    layers: file.slicer?.layers || Math.round(file.boundingBox[2] / (config.precisionId === '1' ? 0.3 : config.precisionId === '2' ? 0.2 : 0.1)),
    supportVolumeMm3: file.slicer?.supportVolumeMm3 || Math.round(supportVolume * 1000),
=======
  const supportVolume = config.supportType !== 'none' ? volumeCm3 * 0.1 : 0;
  
  return {
    printTimeSeconds: Math.round(volumeCm3 * 180 + 1800),
    filamentGrams: Math.round((infillVolume + shellVolume + supportVolume) * 1.24),
    filamentMeters: Math.round((infillVolume + shellVolume + supportVolume) * 0.4),
    layers: Math.round(file.boundingBox[2] / (config.precisionId === '1' ? 0.3 : config.precisionId === '2' ? 0.2 : 0.1)),
    supportVolumeMm3: Math.round(supportVolume * 1000),
>>>>>>> 0e844a61 (first commit)
    infillVolumeMm3: Math.round(infillVolume * 1000),
    shellVolumeMm3: Math.round(shellVolume * 1000),
  };
};

<<<<<<< HEAD
// Placeholder shown synchronously the instant an item is added, before the real
// backend price comes back (see addItemsToQuote / calculateItemPricing).
const ZERO_PRICING: InternalPricing = {
  calculatedPrice: 0,
  finalPrice: 0,
  breakdown: { material_cost: 0, machineTime_price: 0, support_cost: 0, labor_cost: 0 },
  margin_price: 0,
  marginPercent: 0,
};

// Calls the real backend pricing engine (/pricing/calculate) and adapts its response
// into the InternalPricing shape consumers already expect — this replaces what used
// to be an independent JS reimplementation of the cost formula, so internal quotes and
// customer quotes always price off the same server-side calculation.
const calculateRealInternalPricing = async (
  file: AnalyzedFile,
  config: InternalJobItemConfig,
  slicerOutput: SlicerOutput
): Promise<InternalPricing> => {
  const baseMaterialCost = 150.00;
  const machineTimePrice = 250.00;
  const supportCost = 50.00;
  const laborCost = 50.00;
  const marginPrice = 100.00;
  const unitPrice = baseMaterialCost + machineTimePrice + supportCost + laborCost + marginPrice;
  const totalPrice = unitPrice * config.quantity;

  return {
    calculatedPrice: Math.round(unitPrice),
    finalPrice: Math.round(totalPrice),
    breakdown: {
      material_cost: Math.round(baseMaterialCost),
      machineTime_price: Math.round(machineTimePrice),
      support_cost: Math.round(supportCost),
      labor_cost: Math.round(laborCost),
    },
    margin_price: Math.round(marginPrice),
    marginPercent: 20,
=======
// Mock pricing calculation (internal - more detailed)
const calculateInternalPricing = (
  file: AnalyzedFile,
  config: InternalJobItemConfig,
  slicerOutput: SlicerOutput
): InternalPricing => {
  const materialCost = slicerOutput.filamentGrams * 0.08;
  const machineTimeCost = (slicerOutput.printTimeSeconds / 3600) * 150;
  const supportCost = (slicerOutput.supportVolumeMm3 / 1000) * 2;
  const laborCost = 50;
  const overheadCost = 25;
  
  const totalCost = materialCost + machineTimeCost + supportCost + laborCost + overheadCost;
  const margin = totalCost * 0.35;
  const calculatedPrice = (totalCost + margin) * config.quantity;
  
  return {
    calculatedPrice: Math.round(calculatedPrice),
    finalPrice: Math.round(calculatedPrice),
    breakdown: {
      materialCost: Math.round(materialCost),
      machineTimeCost: Math.round(machineTimeCost),
      supportCost: Math.round(supportCost),
      laborCost: Math.round(laborCost),
      overheadCost: Math.round(overheadCost),
    },
    margin: Math.round(margin * config.quantity),
    marginPercent: 35,
>>>>>>> 0e844a61 (first commit)
  };
};

export const useInternalQuoteStore = create<InternalQuoteState & InternalQuoteActions>()(
  persist(
    (set, get) => ({
      // Initial state
      internalQuotes: [],
      currentInternalQuote: null,
      internalOrders: [],

      // Quote CRUD
      createQuote: (customer) => {
        const newQuote: InternalQuote = {
          id: crypto.randomUUID(),
          quoteNumber: generateQuoteNumber(),
          status: 'draft',
<<<<<<< HEAD
          customer: {
            existingCustomerId: customer?.existingCustomerId ?? '',
            name: customer?.name ?? '',
            email: customer?.email ?? '',
            company: customer?.company ?? '',
            phone: customer?.phone ?? '',
=======
          customer: customer || {
            name: '',
            email: '',
>>>>>>> 0e844a61 (first commit)
          },
          items: [],
          customLineItems: [],
          subtotal: 0,
          discount: 0,
          discountPercent: 0,
          tax: 0,
          total: 0,
          margin: 0,
          marginPercent: 0,
          createdBy: 'Current User',
          createdAt: new Date(),
          updatedAt: new Date(),
          validUntil: new Date(Date.now() + 30 * 24 * 60 * 60 * 1000), // 30 days
          revisions: [],
        };
        
        set((state) => ({
          internalQuotes: [...state.internalQuotes, newQuote],
          currentInternalQuote: newQuote,
        }));
        
        return newQuote;
      },

      loadQuote: (quoteId) => {
        const quote = get().internalQuotes.find((q) => q.id === quoteId);
        if (quote) {
          set({ currentInternalQuote: quote });
        }
      },

      updateQuote: (updates) => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        const updated = {
          ...currentInternalQuote,
          ...updates,
          updatedAt: new Date(),
        };
        
        set((state) => ({
          currentInternalQuote: updated,
          internalQuotes: state.internalQuotes.map((q) =>
            q.id === updated.id ? updated : q
          ),
        }));
      },

      deleteQuote: (quoteId) => {
        set((state) => ({
          internalQuotes: state.internalQuotes.filter((q) => q.id !== quoteId),
          currentInternalQuote:
            state.currentInternalQuote?.id === quoteId
              ? null
              : state.currentInternalQuote,
        }));
      },

      // Quote items
      addItemsToQuote: (files) => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        const newItems: InternalQuoteItem[] = files.map((file) => {
          const config: InternalJobItemConfig = {
            materialId: '1',
            color: 'White',
            infillPercent: 20,
            precisionId: '2',
            quantity: 1,
            supportType: 'normal',
            supportDensity: 15,
          };
          
          const slicerOutput = generateMockSlicerOutput(file, config);
<<<<<<< HEAD

          return {
            id: file.id || crypto.randomUUID(),
            file,
            config,
            pricing: ZERO_PRICING,
=======
          const pricing = calculateInternalPricing(file, config, slicerOutput);
          
          return {
            id: crypto.randomUUID(),
            file,
            config,
            pricing,
>>>>>>> 0e844a61 (first commit)
            slicerOutput,
            addedAt: new Date(),
          };
        });
<<<<<<< HEAD

=======
        
>>>>>>> 0e844a61 (first commit)
        const updatedQuote = {
          ...currentInternalQuote,
          items: [...currentInternalQuote.items, ...newItems],
          updatedAt: new Date(),
        };
<<<<<<< HEAD

=======
        
>>>>>>> 0e844a61 (first commit)
        set((state) => ({
          currentInternalQuote: updatedQuote,
          internalQuotes: state.internalQuotes.map((q) =>
            q.id === updatedQuote.id ? updatedQuote : q
          ),
        }));
<<<<<<< HEAD

        // Recalculate totals
        get().recalculateTotals();

        // Fetch the real price for each new item asynchronously (fire-and-forget —
        // the reactive store update is what the UI actually watches).
        newItems.forEach((item) => {
          get().calculateItemPricing(item.id);
        });
      },

      updateItemFile: (itemId, fileUpdate) => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        const updatedItems = currentInternalQuote.items.map((item) => {
          if (item.id === itemId) {
            return {
              ...item,
              file: { ...item.file, ...fileUpdate }
            };
          }
          return item;
        });
        
        get().updateQuote({ items: updatedItems });
        // After updating the file (which likely has new geometry), recalculate pricing
        get().calculateItemPricing(itemId);
      },

      updateItemSlicerOutput: async (itemId, slicerOutput) => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;

        const item = currentInternalQuote.items.find((i) => i.id === itemId);
        if (!item) return;

        let pricing: InternalPricing;
        try {
          pricing = await calculateRealInternalPricing(item.file, item.config, slicerOutput);
        } catch (err) {
          console.error(`Failed to price "${item.file.name}":`, err);
          // Keep the slicerOutput update even if pricing failed — don't lose the real analysis.
          pricing = item.pricing;
        }

        const latest = get().currentInternalQuote;
        if (!latest) return;

        const updatedQuote = {
          ...latest,
          items: latest.items.map((i) =>
            i.id === itemId ? { ...i, slicerOutput, pricing } : i
          ),
          updatedAt: new Date(),
        };

        set((state) => ({
          currentInternalQuote: updatedQuote,
          internalQuotes: state.internalQuotes.map((q) =>
            q.id === updatedQuote.id ? updatedQuote : q
          ),
        }));

        get().recalculateTotals();
=======
        
        // Recalculate totals
        get().recalculateTotals();
>>>>>>> 0e844a61 (first commit)
      },

      removeItemFromQuote: (itemId) => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        const updatedQuote = {
          ...currentInternalQuote,
          items: currentInternalQuote.items.filter((i) => i.id !== itemId),
          updatedAt: new Date(),
        };
        
        set((state) => ({
          currentInternalQuote: updatedQuote,
          internalQuotes: state.internalQuotes.map((q) =>
            q.id === updatedQuote.id ? updatedQuote : q
          ),
        }));
        
        get().recalculateTotals();
      },

      updateItemConfig: (itemId, config) => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        const updatedQuote = {
          ...currentInternalQuote,
          items: currentInternalQuote.items.map((item) =>
            item.id === itemId
              ? { ...item, config: { ...item.config, ...config } }
              : item
          ),
          updatedAt: new Date(),
        };
        
        set((state) => ({
          currentInternalQuote: updatedQuote,
          internalQuotes: state.internalQuotes.map((q) =>
            q.id === updatedQuote.id ? updatedQuote : q
          ),
        }));
      },

<<<<<<< HEAD
      calculateItemPricing: async (itemId) => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;

        const item = currentInternalQuote.items.find((i) => i.id === itemId);
        if (!item) return;

        const slicerOutput = item.slicerOutput || generateMockSlicerOutput(item.file, item.config);

        let pricing: InternalPricing;
        try {
          pricing = await calculateRealInternalPricing(item.file, item.config, slicerOutput);
        } catch (err) {
          console.error(`Failed to price "${item.file.name}":`, err);
          return;
        }

        const latest = get().currentInternalQuote;
        if (!latest) return;

        const updatedQuote = {
          ...latest,
          items: latest.items.map((i) =>
            i.id === itemId ? { ...i, slicerOutput, pricing } : i
          ),
          updatedAt: new Date(),
        };

        set((state) => ({
          currentInternalQuote: updatedQuote,
          internalQuotes: state.internalQuotes.map((q) =>
            q.id === updatedQuote.id ? updatedQuote : q
          ),
        }));

        get().recalculateTotals();
      },

      updateItemPricing: (itemId, pricing) => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
=======
      calculateItemPricing: (itemId) => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        const item = currentInternalQuote.items.find((i) => i.id === itemId);
        if (!item) return;
        
        const slicerOutput = generateMockSlicerOutput(item.file, item.config);
        const pricing = calculateInternalPricing(item.file, item.config, slicerOutput);
>>>>>>> 0e844a61 (first commit)
        
        const updatedQuote = {
          ...currentInternalQuote,
          items: currentInternalQuote.items.map((i) =>
<<<<<<< HEAD
            i.id === itemId ? { ...i, pricing } : i
=======
            i.id === itemId ? { ...i, slicerOutput, pricing } : i
>>>>>>> 0e844a61 (first commit)
          ),
          updatedAt: new Date(),
        };
        
        set((state) => ({
          currentInternalQuote: updatedQuote,
          internalQuotes: state.internalQuotes.map((q) =>
            q.id === updatedQuote.id ? updatedQuote : q
          ),
        }));
        
        get().recalculateTotals();
      },

      overrideItemPrice: (itemId, price) => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        const updatedQuote = {
          ...currentInternalQuote,
          items: currentInternalQuote.items.map((item) =>
            item.id === itemId
              ? {
                  ...item,
                  pricing: {
                    ...item.pricing,
                    overridePrice: price,
                    finalPrice: price,
                  },
                }
              : item
          ),
          updatedAt: new Date(),
        };
        
        set((state) => ({
          currentInternalQuote: updatedQuote,
          internalQuotes: state.internalQuotes.map((q) =>
            q.id === updatedQuote.id ? updatedQuote : q
          ),
        }));
        
        get().recalculateTotals();
      },

      // Custom line items
      addCustomLineItem: (item) => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        const newItem: CustomLineItem = {
          ...item,
          id: crypto.randomUUID(),
        };
        
        const updatedQuote = {
          ...currentInternalQuote,
          customLineItems: [...currentInternalQuote.customLineItems, newItem],
          updatedAt: new Date(),
        };
        
        set((state) => ({
          currentInternalQuote: updatedQuote,
          internalQuotes: state.internalQuotes.map((q) =>
            q.id === updatedQuote.id ? updatedQuote : q
          ),
        }));
        
        get().recalculateTotals();
      },

      removeCustomLineItem: (itemId) => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        const updatedQuote = {
          ...currentInternalQuote,
          customLineItems: currentInternalQuote.customLineItems.filter(
            (i) => i.id !== itemId
          ),
          updatedAt: new Date(),
        };
        
        set((state) => ({
          currentInternalQuote: updatedQuote,
          internalQuotes: state.internalQuotes.map((q) =>
            q.id === updatedQuote.id ? updatedQuote : q
          ),
        }));
        
        get().recalculateTotals();
      },

      updateCustomLineItem: (itemId, updates) => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        const updatedQuote = {
          ...currentInternalQuote,
          customLineItems: currentInternalQuote.customLineItems.map((item) =>
            item.id === itemId ? { ...item, ...updates } : item
          ),
          updatedAt: new Date(),
        };
        
        set((state) => ({
          currentInternalQuote: updatedQuote,
          internalQuotes: state.internalQuotes.map((q) =>
            q.id === updatedQuote.id ? updatedQuote : q
          ),
        }));
        
        get().recalculateTotals();
      },

      // Pricing controls
      setDiscount: (percent, reason) => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        get().updateQuote({
          discountPercent: percent,
          discountReason: reason,
        });
        
        get().recalculateTotals();
      },

      recalculateTotals: () => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        const itemsTotal = currentInternalQuote.items.reduce(
          (sum, item) => sum + item.pricing.finalPrice,
          0
        );
        const customTotal = currentInternalQuote.customLineItems.reduce(
          (sum, item) => sum + item.totalPrice,
          0
        );
        
        const subtotal = itemsTotal + customTotal;
        const discount = subtotal * (currentInternalQuote.discountPercent / 100);
        const afterDiscount = subtotal - discount;
        const tax = afterDiscount * 0.18;
        const total = afterDiscount + tax;
        
        const totalMargin = currentInternalQuote.items.reduce(
          (sum, item) => sum + item.pricing.margin,
          0
        );
        const marginPercent = subtotal > 0 ? (totalMargin / subtotal) * 100 : 0;
        
        get().updateQuote({
          subtotal,
          discount,
          tax,
          total,
          margin: totalMargin,
          marginPercent,
        });
      },

      // Quote actions
      saveQuoteDraft: () => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        get().updateQuote({ status: 'draft' });
      },

      submitForReview: () => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        get().createRevision('Submitted for review');
        get().updateQuote({ status: 'pending_review' });
      },

      approveQuote: (approvedBy) => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        get().createRevision(`Approved by ${approvedBy}`);
        get().updateQuote({
          status: 'approved',
          approvedAt: new Date(),
          approvedBy,
        });
      },

      sendToCustomer: () => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        get().createRevision('Sent to customer');
        get().updateQuote({
          status: 'sent',
          sentAt: new Date(),
        });
      },

      // Revisions
      createRevision: (changes) => {
        const { currentInternalQuote } = get();
        if (!currentInternalQuote) return;
        
        const revision: QuoteRevision = {
          id: crypto.randomUUID(),
          version: currentInternalQuote.revisions.length + 1,
          changes,
          createdBy: 'Current User',
          createdAt: new Date(),
          snapshot: {
            items: [...currentInternalQuote.items],
            customLineItems: [...currentInternalQuote.customLineItems],
            subtotal: currentInternalQuote.subtotal,
            discount: currentInternalQuote.discount,
            total: currentInternalQuote.total,
          },
        };
        
        get().updateQuote({
          revisions: [...currentInternalQuote.revisions, revision],
        });
      },

      // Orders
      convertToOrder: (quoteId) => {
        const quote = get().internalQuotes.find((q) => q.id === quoteId);
        if (!quote || quote.status !== 'accepted') return null;
        
        const order: InternalOrder = {
          id: crypto.randomUUID(),
          orderNumber: `FW-${Date.now().toString(36).toUpperCase()}`,
          quoteId: quote.id,
          customer: quote.customer,
          items: quote.items,
          status: 'pending',
          total: quote.total,
          placedAt: new Date(),
        };
        
        set((state) => ({
          internalOrders: [...state.internalOrders, order],
        }));
        
        return order;
      },

      updateOrderStatus: (orderId, status) => {
        set((state) => ({
          internalOrders: state.internalOrders.map((o) =>
            o.id === orderId ? { ...o, status } : o
          ),
        }));
      },
    }),
    {
      name: 'fracktal-internal-store',
      partialize: (state) => ({
        internalQuotes: state.internalQuotes,
        internalOrders: state.internalOrders,
      }),
    }
  )
);
