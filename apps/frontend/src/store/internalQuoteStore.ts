import { create } from 'zustand';
import { queryClient } from '@/lib/queryClient';
import { QUERY_KEYS } from '@/hooks/useReferenceData';
import { calculatePrice } from '@/lib/api';
import { GST_RATE } from '@/lib/money';
import { computeQuoteTotals } from '@/lib/quoteTotals';
import { defaultQuoteMaterial } from '@/lib/defaultMaterial';
import type {
  InternalQuote,
  InternalQuoteItem,
  InternalJobItemConfig,
  InternalPricing,
  SlicerOutput,
  CustomLineItem,
  QuoteRevision,
  CustomerAssignment,
} from '@/types/internal';
import type { AnalyzedFile, MaterialOption } from '@/types/customer';

// ===========================================
// INTERNAL QUOTE STORE
// ===========================================
//
// Was previously zustand's `persist` middleware backing two extra arrays,
// `internalQuotes`/`internalOrders`, that every action kept in sync
// alongside `currentInternalQuote` and wrote unbounded to localStorage on
// every createQuote()/item update. Confirmed dead 2026-08-24: grepped for
// real readers of either field (and of the loadQuote/deleteQuote/
// convertToOrder/updateOrderStatus actions that only existed to operate on
// them) across the whole frontend — zero, both list pages moved to
// useInternalData.ts's react-query hooks in an earlier pass. Removed
// entirely rather than capped, since nothing reads them at all; only
// `currentInternalQuote` (which was never persisted in the first place —
// the old persist() config's partialize excluded it) is live state.

interface InternalQuoteState {
  // Current quote being edited
  currentInternalQuote: InternalQuote | null;
}

interface InternalQuoteActions {
  // Quote CRUD
  createQuote: (customer?: CustomerAssignment, sourceOrderId?: string) => InternalQuote;
  updateQuote: (updates: Partial<InternalQuote>) => void;

  // Quote items
  // price: false when the caller prices the parts itself (an order's parts
  // come with the slice and price the customer was quoted).
  addItemsToQuote: (files: AnalyzedFile[], options?: { price?: boolean }) => void;
  removeItemFromQuote: (itemId: string) => void;
  updateItemConfig: (itemId: string, config: Partial<InternalJobItemConfig>) => void;
  updateItemFile: (itemId: string, fileUpdate: Partial<AnalyzedFile>) => void;
  updateItemSlicerOutput: (itemId: string, slicerOutput: SlicerOutput) => Promise<void>;
  calculateItemPricing: (itemId: string) => Promise<void>;
  // provisional: priced by the retired estimator (12-14 Oct 2026), not a
  // real slice; left out of date so Calculate slices it before it is sent.
  setItemAnalysis: (itemId: string, slicerOutput: SlicerOutput, pricing: InternalPricing, options?: { provisional?: boolean }) => void;
  // slicer: a /pricing/calculate response's slice (raw), kept as the part's
  // slice when it is one; otherwise the part keeps its current slice.
  updateItemPricing: (itemId: string, pricing: InternalPricing, pricedConfigKey?: string, slicer?: unknown) => void;
  overrideItemPrice: (itemId: string, price: number) => void;
  setCannotPrint: (itemId: string, cannotPrint: boolean, reason?: string) => void;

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
  const supportVolume = file.slicer?.supportVolumeMm3 !== undefined
    ? (file.slicer.supportVolumeMm3 / 1000)
    : (config.supportType !== 'none' ? volumeCm3 * 0.1 : 0);

  const materials = queryClient.getQueryData<MaterialOption[]>(QUERY_KEYS.materials) || [];
  const material = materials.find((m) => m.id === config.materialId);
  const density = material?.density ?? 1.24;

  const estimatedMassGrams = Math.round((infillVolume + shellVolume + supportVolume) * density);

  return {
    estimate: true,
    printTimeSeconds: file.slicer?.printTimeSeconds ?? Math.round(volumeCm3 * 180 + 1800),
    filamentGrams: file.slicer?.filamentGrams ?? estimatedMassGrams,
    filamentMeters: file.slicer?.filamentMeters ?? Math.round((infillVolume + shellVolume + supportVolume) * 0.4),
    massGrams: file.slicer?.massGrams ?? estimatedMassGrams,
    layers: file.slicer?.layers ?? Math.round(file.boundingBox[2] / (config.precisionId === '1' ? 0.3 : config.precisionId === '2' ? 0.2 : 0.1)),
    supportVolumeMm3: file.slicer?.supportVolumeMm3 ?? Math.round(supportVolume * 1000),
    infillVolumeMm3: Math.round(infillVolume * 1000),
    shellVolumeMm3: Math.round(shellVolume * 1000),
  };
};

// Everything the price of a part depends on. A part whose settings still
// match the ones it was priced with needs no new price: Calculate used to
// re-slice every part, which took minutes on large meshes (2026-10-26).
export const pricingConfigKey = (config: InternalJobItemConfig): string => JSON.stringify([
  config.materialId ?? null, config.processId ?? null, config.machineId || null,
  config.infillPercent ?? null, config.precisionId ?? null, config.quantity ?? 1,
  config.supportMode ?? (config.supportType === 'none' ? 'off' : 'auto'), config.color ?? null,
  config.rotationXDeg ?? 0, config.rotationYDeg ?? 0, config.rotationZDeg ?? 0,
]);

// A part's price is out of date when its settings changed after the price
// was made from a real slice. Cannot Print parts and hand-set prices are
// never stale. The builder blocks Send while any part is stale.
export const isPriceStale = (item: InternalQuoteItem): boolean =>
  !item.cannotPrint
  && !!item.slicerOutput && !item.slicerOutput.estimate
  && item.pricing.overridePrice == null
  && item.pricedConfigKey !== pricingConfigKey(item.config);

// A slice result can come back after staff marked the part Cannot Print.
// Keep the part at ₹0 then, and keep the new price as the one Cannot Print
// restores when it is switched off (#486).
const withSlicedPrice = (
  item: InternalQuoteItem,
  slicerOutput: SlicerOutput,
  pricing: InternalPricing,
  pricedConfigKey: string | undefined,
): InternalQuoteItem => (item.cannotPrint
  ? { ...item, slicerOutput, previousPricing: pricing, previousPricingError: undefined, pricedConfigKey }
  : { ...item, slicerOutput, pricing, pricingError: undefined, pricedConfigKey });

// The part's orientation, as the customer priced it: re-pricing without it
// sliced the part as uploaded, a different price (and never a cached slice).
export const rotationOf = (config: InternalJobItemConfig) => ({
  rotationXDeg: config.rotationXDeg ?? 0,
  rotationYDeg: config.rotationYDeg ?? 0,
  rotationZDeg: config.rotationZDeg ?? 0,
});

// Placeholder shown synchronously the instant an item is added, before the real
// backend price comes back (see addItemsToQuote / calculateItemPricing).
const ZERO_PRICING: InternalPricing = {
  calculatedPrice: 0,
  finalPrice: 0,
  breakdown: { material_cost: 0, machineTime_price: 0, support_cost: 0, post_processing_cost: 0 },
  margin_price: 0,
  marginPercent: 0,
};

// Calls the real backend pricing engine (/pricing/calculate) and adapts its response
// into the InternalPricing shape consumers already expect — this replaces what used
// to be an independent JS reimplementation of the cost formula, so internal quotes and
// customer quotes always price off the same server-side calculation.
// The slice a /pricing/calculate response was priced from: the backend
// slices the part itself and returns its figures. Undefined when it sent none.
const realSliceOf = (slicer: unknown): SlicerOutput | undefined => {
  const s = slicer as Partial<SlicerOutput> | null | undefined;
  return s && typeof s.printTimeSeconds === 'number' && typeof s.layers === 'number'
    ? { ...(s as SlicerOutput), estimate: false }
    : undefined;
};

const calculateRealInternalPricing = async (
  file: AnalyzedFile,
  config: InternalJobItemConfig,
  slicerOutput: SlicerOutput
): Promise<{ pricing: InternalPricing; slice?: SlicerOutput }> => {
  const result = await calculatePrice({
    uploadedFileId: file.url || file.name,
    config: {
      materialId: config.materialId,
      infillPercent: config.infillPercent,
      precisionId: config.precisionId,
      quantity: config.quantity,
      machineId: config.machineId,
      processId: config.processId,
      supportMode: config.supportMode ?? (config.supportType === 'none' ? 'off' : 'auto'),
      // Was missing from this call — the internal quote builder's own
      // re-slice never sent color, so it never reached the QuoteLineItem
      // an internal-flow order snapshots (issue #132).
      color: config.color,
      ...rotationOf(config),
    },
  });

  // To the paisa, as the customer is quoted: whole rupees here made a
  // re-sliced ₹1,478.35 part save as ₹1,478.
  const paise = (rupees: number) => Math.round(rupees * 100) / 100;
  const pricing: InternalPricing = {
    quoteLineId: result.quoteLineId,
    calculatedPrice: paise(result.unit_price),
    finalPrice: paise(result.total_price),
    breakdown: {
      material_cost: paise(result.material_cost),
      machineTime_price: paise(result.machineTime_price),
      support_cost: paise(result.support_cost),
      post_processing_cost: paise(result.post_processing_cost),
    },
    margin_price: paise(result.margin_price),
    marginPercent: result.marginPercent,
    // Real, weight-based per-part estimate (money.py's
    // compute_shipping_price) — was previously not captured at all here,
    // so InternalQuoteBuilder.tsx hardcoded an unrelated flat ₹150 on
    // every line item instead of using this real number. See
    // PricingBreakdown.shipping_price in api.ts's calculatePrice().
    shippingPrice: result.shipping_price,
    supportsRequired: result.supportsRequired,
    supportGrams: result.supportGrams,
    supportTimeSeconds: result.supportTimeSeconds,
    engineSnapshotJson: result.engineSnapshotJson,
    engineVersion: result.engineVersion,
  };
  return { pricing, slice: realSliceOf(result.slicer) };
};

export const useInternalQuoteStore = create<InternalQuoteState & InternalQuoteActions>()(
  (set, get) => ({
    // Initial state
    currentInternalQuote: null,

    // Quote CRUD
    createQuote: (customer, sourceOrderId) => {
      const newQuote: InternalQuote = {
        id: crypto.randomUUID(),
        quoteNumber: generateQuoteNumber(),
        sourceOrderId,
        status: 'draft',
        customer: {
          existingCustomerId: customer?.existingCustomerId ?? '',
          name: customer?.name ?? '',
          email: customer?.email ?? '',
          company: customer?.company ?? '',
          phone: customer?.phone ?? '',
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

      set({ currentInternalQuote: newQuote });

      return newQuote;
    },

    updateQuote: (updates) => {
      const { currentInternalQuote } = get();
      if (!currentInternalQuote) return;

      const updated = {
        ...currentInternalQuote,
        ...updates,
        updatedAt: new Date(),
      };

      set({ currentInternalQuote: updated });
    },

    // Quote items
    addItemsToQuote: (files, options) => {
      const { currentInternalQuote } = get();
      if (!currentInternalQuote) return;

      // A real material id, the same default the builder gives an order's
      // parts. The name 'PLA' priced fine (pricing matches names too) but the
      // quote line was saved with no material (Metorite 1559). 'PLA' is left
      // only for when the materials list has not loaded yet (or has no
      // active FDM material); the server links that name to its material.
      const materials = queryClient.getQueryData<MaterialOption[]>(QUERY_KEYS.materials) ?? [];
      const startMaterialId = defaultQuoteMaterial(materials)?.id ?? 'PLA';

      const newItems: InternalQuoteItem[] = files.map((file) => {
        const config: InternalJobItemConfig = {
          materialId: startMaterialId,
          color: 'White',
          infillPercent: 20,
          precisionId: '2',
          quantity: 1,
          supportMode: 'auto',
          supportType: 'tree',
        };

        const slicerOutput = generateMockSlicerOutput(file, config);

        return {
          id: file.id || crypto.randomUUID(),
          file,
          config,
          pricing: ZERO_PRICING,
          slicerOutput,
          addedAt: new Date(),
        };
      });

      const updatedQuote = {
        ...currentInternalQuote,
        items: [...currentInternalQuote.items, ...newItems],
        updatedAt: new Date(),
      };

      set({ currentInternalQuote: updatedQuote });

      // Recalculate totals
      get().recalculateTotals();

      // Fetch the real price for each new item asynchronously (fire-and-forget —
      // the reactive store update is what the UI actually watches).
      if (options?.price === false) return;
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
      // No re-price here: Analyse (the one caller) follows this with
      // updateItemSlicerOutput, which prices once with the fresh slice.
      // Pricing here too made every Analyse click cost /analyze + 2x
      // /calculate, with the two price responses racing (#372).
    },

    updateItemSlicerOutput: async (itemId, slicerOutput) => {
      const { currentInternalQuote } = get();
      if (!currentInternalQuote) return;

      const item = currentInternalQuote.items.find((i) => i.id === itemId);
      if (!item) return;

      let pricing: InternalPricing;
      let pricedSlice: SlicerOutput | undefined;
      let pricingError: string | undefined;
      try {
        ({ pricing, slice: pricedSlice } = await calculateRealInternalPricing(item.file, item.config, slicerOutput));
      } catch (err: any) {
        console.error(`Failed to price "${item.file.name}":`, err);
        // Keep the slicerOutput update even if pricing failed — don't lose the real analysis.
        pricing = item.pricing;
        // The reason, so staff see why and price it by hand (as calculateItemPricing does).
        const detail = err?.response?.data?.detail;
        pricingError = (typeof detail === 'string' ? detail : detail?.message) || err?.message || 'Automatic pricing failed';
      }

      const latest = get().currentInternalQuote;
      if (!latest) return;

      // The slice the price came from, not /analyze's: that one runs on
      // analyzeFile's default printer, the price on the machine the server
      // picks, so their print times differ (Metorite 1559).
      const updatedQuote = {
        ...latest,
        items: latest.items.map((i) => {
          if (i.id !== itemId) return i;
          // A failed price leaves the part on its old price, so it keeps the
          // settings that price was made with: stamping the current ones
          // made a changed part look up to date and let Send go out at the
          // old settings' price.
          const configKey = pricingError ? i.pricedConfigKey : pricingConfigKey(item.config);
          const updated = withSlicedPrice(i, pricedSlice ?? slicerOutput, pricing, configKey);
          return pricingError ? { ...updated, pricingError } : updated;
        }),
        updatedAt: new Date(),
      };

      set({ currentInternalQuote: updatedQuote });

      get().recalculateTotals();
    },

    removeItemFromQuote: (itemId) => {
      const { currentInternalQuote } = get();
      if (!currentInternalQuote) return;

      const updatedQuote = {
        ...currentInternalQuote,
        items: currentInternalQuote.items.filter((i) => i.id !== itemId),
        updatedAt: new Date(),
      };

      set({ currentInternalQuote: updatedQuote });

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

      set({ currentInternalQuote: updatedQuote });
    },

    calculateItemPricing: async (itemId) => {
      const { currentInternalQuote } = get();
      if (!currentInternalQuote) return;

      const item = currentInternalQuote.items.find((i) => i.id === itemId);
      if (!item || item.cannotPrint) return;

      const slicerOutput = item.slicerOutput || generateMockSlicerOutput(item.file, item.config);

      let pricing: InternalPricing;
      let pricedSlice: SlicerOutput | undefined;
      try {
        ({ pricing, slice: pricedSlice } = await calculateRealInternalPricing(item.file, item.config, slicerOutput));
      } catch (err: any) {
        // A 4xx is the server declining this part (e.g. too complex to slice):
        // expected, staff price it by hand. Only other failures are errors.
        const status = err?.response?.status;
        (status >= 400 && status < 500 ? console.warn : console.error)(`Could not price "${item.file.name}" automatically:`, err?.response?.data?.detail ?? err);
        // Keep the reason on the part so staff see it and enter a price by
        // hand, instead of the part silently staying at ₹0.
        const detail = err?.response?.data?.detail;
        const reason = (typeof detail === 'string' ? detail : detail?.message) || err?.message || 'Automatic pricing failed';
        const failed = get().currentInternalQuote;
        if (failed) {
          set({ currentInternalQuote: { ...failed, items: failed.items.map((i) => (i.id === itemId ? { ...i, pricingError: reason } : i)) } });
        }
        return;
      }

      const latest = get().currentInternalQuote;
      if (!latest) return;

      // Keep the slice the price was made from: this kept the pre-slice
      // estimate, so every new part was saved with no layers, print time or
      // filament (Metorite 1559). With no slice in the response, keep the
      // part's current one (a real slice may have arrived meanwhile).
      const updatedQuote = {
        ...latest,
        items: latest.items.map((i) =>
          i.id === itemId
            ? withSlicedPrice(i, pricedSlice ?? i.slicerOutput ?? slicerOutput, pricing, pricingConfigKey(item.config))
            : i
        ),
        updatedAt: new Date(),
      };

      set({ currentInternalQuote: updatedQuote });

      get().recalculateTotals();
    },

    // Sets slicerOutput + pricing directly from data the caller already
    // has (e.g. an Order/Project item's linked QuoteLineItem, which
    // persists the real slicerJson + cost breakdown from the customer's
    // own /pricing/calculate call) -- no network call, unlike
    // calculateItemPricing/updateItemSlicerOutput, which both re-run the
    // pricing engine (and calculateItemPricing falls back to a MOCK
    // slicerOutput -- generateMockSlicerOutput's rough pre-slice
    // estimate, not real physics -- whenever slicerOutput isn't already
    // set, which produced ~0g mass on real orders). The customer was
    // already charged a real, server-computed price; re-deriving it here
    // is redundant at best and wrong at worst if inputs drift.
    setItemAnalysis: (itemId, slicerOutput, pricing, options) => {
      const { currentInternalQuote } = get();
      if (!currentInternalQuote) return;

      const updatedQuote = {
        ...currentInternalQuote,
        items: currentInternalQuote.items.map((i) =>
          i.id === itemId
            ? {
                ...i, slicerOutput, pricing, pricingError: undefined,
                pricedConfigKey: options?.provisional ? undefined : pricingConfigKey(i.config),
              }
            : i
        ),
        updatedAt: new Date(),
      };

      set({ currentInternalQuote: updatedQuote });

      get().recalculateTotals();
    },

    updateItemPricing: (itemId, pricing, pricedConfigKey, slicer) => {
      const { currentInternalQuote } = get();
      if (!currentInternalQuote) return;

      // The slice the new price came from, so a re-priced part saves its
      // figures, not the earlier slice's (Metorite 1559).
      const pricedSlice = realSliceOf(slicer);
      const updatedQuote = {
        ...currentInternalQuote,
        items: currentInternalQuote.items.map((i) =>
          i.id === itemId
            ? { ...i, pricing, ...(pricedConfigKey ? { pricedConfigKey } : {}), ...(pricedSlice ? { slicerOutput: pricedSlice } : {}) }
            : i
        ),
        updatedAt: new Date(),
      };

      set({ currentInternalQuote: updatedQuote });

      get().recalculateTotals();
    },

    // Staff set a part's UNIT price by hand (a part that couldn't be priced
    // automatically, or a price they decided on). calculatedPrice is per
    // unit and is what the quote line saves; finalPrice is the line total.
    overrideItemPrice: (itemId, price) => {
      const { currentInternalQuote } = get();
      if (!currentInternalQuote) return;
      const unit = Math.max(0, Math.round(price * 100) / 100);

      const updatedQuote = {
        ...currentInternalQuote,
        items: currentInternalQuote.items.map((item) =>
          item.id === itemId
            ? {
                ...item,
                pricingError: undefined,
                // A typed price has no cost split, margin or engine result
                // behind it: keeping the automatic ones left them in the
                // summary, and the engine snapshot would have priced an order
                // made from this quote at the old automatic price.
                pricing: {
                  ...item.pricing,
                  overridePrice: unit,
                  calculatedPrice: unit,
                  finalPrice: Math.round(unit * (item.config.quantity || 1) * 100) / 100,
                  breakdown: { material_cost: 0, machineTime_price: 0, support_cost: 0, post_processing_cost: 0 },
                  margin_price: 0,
                  marginPercent: 0,
                  engineSnapshotJson: undefined,
                  engineVersion: undefined,
                },
              }
            : item
        ),
        updatedAt: new Date(),
      };

      set({ currentInternalQuote: updatedQuote });

      get().recalculateTotals();
    },

    setCannotPrint: (itemId, cannotPrint, reason) => {
      const { currentInternalQuote } = get();
      if (!currentInternalQuote) return;

      const updatedQuote = {
        ...currentInternalQuote,
        items: currentInternalQuote.items.map((item) => {
          if (item.id !== itemId) return item;
          if (cannotPrint) {
            return {
              ...item,
              cannotPrint: true,
              cannotPrintReason: reason || 'Cannot be printed',
              previousPricing: item.cannotPrint ? (item.previousPricing ?? item.pricing) : item.pricing,
              previousPricingError: item.cannotPrint ? (item.previousPricingError ?? item.pricingError) : item.pricingError,
              pricingError: undefined,
              pricing: {
                ...item.pricing,
                calculatedPrice: 0,
                finalPrice: 0,
                breakdown: { material_cost: 0, machineTime_price: 0, support_cost: 0, post_processing_cost: 0 },
                margin_price: 0,
                marginPercent: 0,
                overridePrice: 0,
              },
            };
          }
          return {
            ...item,
            cannotPrint: false,
            cannotPrintReason: undefined,
            pricing: item.previousPricing ?? item.pricing,
            pricingError: item.previousPricingError,
            previousPricing: undefined,
            previousPricingError: undefined,
          };
        }),
        updatedAt: new Date(),
      };

      set({ currentInternalQuote: updatedQuote });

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

      set({ currentInternalQuote: updatedQuote });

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

      set({ currentInternalQuote: updatedQuote });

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

      set({ currentInternalQuote: updatedQuote });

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

      const customTotal = currentInternalQuote.customLineItems.reduce(
        (sum, item) => sum + item.totalPrice,
        0
      );
      // Per-unit margin x quantity, minus the discount; % is a markup on
      // cost like each part's own -- see lib/quoteTotals.ts (#374).
      const totals = computeQuoteTotals(
        currentInternalQuote.items
          .filter((item) => !item.cannotPrint)
          .map((item) => ({
            quantity: item.config.quantity || 1,
            finalPrice: item.pricing.finalPrice,
            // The same unit price InternalQuoteBuilder saves on the quote
            // line (calculatedPrice || finalPrice), so the preview builds
            // each line exactly as quote_totals.py does.
            unitPrice: item.pricing.calculatedPrice || item.pricing.finalPrice,
            marginPerUnit: item.pricing.margin_price,
            pricedByHand: item.pricing.overridePrice != null,
          })),
        customTotal,
        currentInternalQuote.discountPercent,
      );

      get().updateQuote(totals);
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
  })
);
