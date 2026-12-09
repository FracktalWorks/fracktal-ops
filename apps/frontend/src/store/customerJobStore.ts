import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { queryClient } from '@/lib/queryClient';
import { QUERY_KEYS } from '@/hooks/useReferenceData';
import { calculatePrice } from '@/lib/api';
import { GST_RATE } from '@/lib/money';
import { LocalFileCache } from '@/lib/blobRegistry';
import { hybridStorage } from './hybridStorage';
import type {
  Job,
  JobItem,
  JobItemConfig,
  CartItem,
  CheckoutInfo,
  Order,
  CustomerQuote,
  AnalyzedFile,
  MockPricing,
  OrderStatus,
  UnitType,
  ViewerState,
  MaterialOption,
} from '@/types/customer';

// ===========================================
// CUSTOMER JOB STORE
// ===========================================

interface CustomerJobState {
  // Current job being built
  currentJob: Job | null;

  // Cart
  cart: CartItem[];

  // Checkout info
  checkoutInfo: Partial<CheckoutInfo> | null;

  // Orders history
  orders: Order[];

  // Customer quotes (received from internal)
  quotes: CustomerQuote[];
}

interface CustomerJobActions {
  // Job actions
  createJob: () => void;
  addFilesToJob: (files: AnalyzedFile[]) => void;
  removeFileFromJob: (itemId: string) => void;
  updateItemConfig: (itemId: string, config: Partial<JobItemConfig>) => void;
  updateItemViewer: (itemId: string, viewer: Partial<ViewerState>) => void;
  updateItemComments: (itemId: string, comments: string) => void;
  calculateItemPricing: (itemId: string) => Promise<void>;
  /** Save the real slicer-calculated price into the item so addToCart uses it */
  updateItemPricing: (itemId: string, pricing: { unitPrice: number; totalPrice: number }) => void;
  /** Patch the file object on a job item (e.g. after background upload gives us a persistent URL) */
  updateFileInJob: (itemId: string, fileUpdate: Partial<AnalyzedFile>) => void;
  /**
   * Swap the UploadedFile ID on a job item after an "Optimise Model" bake.
   * Updates file.id, file.url (used as uploadedFileId by calculateRealPricing)
   * and clears stale pricing so the next Calculate uses the new rotated mesh.
   * originalFileId is accepted for logging/audit but not persisted to state.
   */
  swapFileIdInJob: (itemId: string, newUploadedFileId: string, originalFileId: string, newFileUrl?: string) => void;
  clearJob: () => void;
  setCurrentJob: (job: Job | null) => void;

  // Cart actions
  addToCart: (itemIds: string[]) => void;
  removeFromCart: (itemId: string) => void;
  updateCartQuantity: (itemId: string, quantity: number) => void;
  clearCart: () => void;
  getCartTotal: () => number;

  // Checkout actions
  setCheckoutInfo: (info: Partial<CheckoutInfo>) => void;
  /** deliveryCost: the server's charge (checkout's estimate, which the
   *  server checks), not a guess (#571). */
  placeOrderWithCheckout: (info: Partial<CheckoutInfo>, deliveryCost?: number) => Order | null;
  placeOrder: () => Order | null;

  // Quote actions
  approveQuote: (quoteId: string) => void;
  rejectQuote: (quoteId: string) => void;

  // Reset state (e.g. on logout)
  reset: () => void;
}

// Calls the real backend pricing engine (/pricing/calculate) and adapts its response
// into the MockPricing shape consumers already expect. Requires the file to have gone
// through the real slicer analysis (file.slicer) — returns null otherwise rather than
// fabricating a number, so a stale/rough estimate never gets shown as if it were real.
const calculateRealPricing = async (file: AnalyzedFile, config: JobItemConfig): Promise<MockPricing | null> => {
  if (!file.slicer) {
    // Transient/expected before the first Calculate runs a real slice —
    // the card's Calculate button is the path that populates file.slicer.
    console.debug(`Skipping price for "${file.name}" — no slicer analysis yet.`);
    return null;
  }
  // addFilesToJob defaults every new item's config to materialId: '1' /
  // precisionId: '2' — stub sentinels from before the DB-backed material
  // list existed, still used as the initial placeholder throughout this
  // file and CustomerHomePage.tsx (out of scope to change here). Real
  // selection overwrites materialId with the actual Material id/name once
  // the customer picks one. Found live 2026-08-10: unrelated config-sync
  // effects (e.g. defaulting precisionOptionId) can trigger a
  // recalculation through this same path before that selection happens —
  // matching by id OR name here mirrors pricing.py's own resolution
  // exactly (`m.name.lower() == material_id.lower() or m.id ==
  // material_id`), so this catches the real "not actually a material
  // yet" case rather than guessing at specific placeholder strings like
  // '1'. Same "not ready yet" shape as the !file.slicer guard above — a
  // skip, not an error, since this was never a real request.
  const knownMaterials = queryClient.getQueryData<MaterialOption[]>(QUERY_KEYS.materials) || [];
  const materialIsReal = knownMaterials.some(
    (m) => m.id === config.materialId || m.name.toLowerCase() === config.materialId.toLowerCase()
  );
  if (!materialIsReal) {
    console.debug(`Skipping price for "${file.name}" — no material selected yet ("${config.materialId}" isn't a real material).`);
    return null;
  }

  const uploadedFileId = file.url || file.name;
  const result = await calculatePrice({
    uploadedFileId,
    config: {
      materialId: config.materialId,
      infillPercent: config.infillPercent,
      precisionId: config.precisionId,
      quantity: config.quantity,
      // Process keyword resolved from the chosen application (e.g. 'FDM', 'SLA') —
      // the backend maps it to the matching cost model; absent → FDM.
      processId: config.selectedProcessKey ?? undefined,
      rotationXDeg: config.rotationXDeg,
      rotationYDeg: config.rotationYDeg,
      rotationZDeg: config.rotationZDeg,
      // Supports are automatic (added only where needed); not a customer choice.
      supportMode: 'auto',
      // Same gap as rotation/supportEnabled above — color was never sent
      // from this auto-recalculate path either (issue #132).
      color: config.color,
    },
  });

  const volumeCm3 = file.volumeMm3 / 1000;
  return {
    unitPrice: Math.round(result.unit_price),
    totalPrice: Math.round(result.total_price),
    breakdown: {
      materialCost: Math.round(result.material_cost),
      printingCost: Math.round(result.machineTime_price),
      finishingCost: Math.round(result.support_cost + result.post_processing_cost),
    },
    estimatedDays: Math.ceil(volumeCm3 / 50) + 2,
    quoteLineId: result.quoteLineId,
    // Real, material-aware verdict/score from this same pricing response —
    // see MockPricing's doc. Threaded through so the project-level DFM
    // gate (CustomerHomePage.tsx's "Get Quote for Entire Project") can use
    // it instead of the stale upload-time score.
    dfmVerdict: result.dfmVerdict,
    dfmScore: result.dfmScore,
  };
};

// Generate order number
const generateOrderNumber = () => {
  return `FW-${Date.now().toString(36).toUpperCase()}`;
};

/** Config keys a price depends on (#343). Labels such as the application
 *  category, the file link (its signature changes on every response) and
 *  review flags are not price inputs. */
export const PRICE_INPUT_KEYS = [
  'materialId', 'color', 'infillPercent', 'infillOptionId', 'precisionId', 'precisionOptionId',
  'quantity', 'selectedProcessKey', 'rotationXDeg', 'rotationYDeg', 'rotationZDeg', 'supportMode',
] as const;

export function priceInputsChanged(current: Partial<JobItemConfig>, update: Partial<JobItemConfig>): boolean {
  return PRICE_INPUT_KEYS.some(
    (k) => k in update && (update as any)[k] !== (current as any)[k],
  );
}

export const useCustomerJobStore = create<CustomerJobState & CustomerJobActions>()(
  persist(
    (set, get) => ({
      // Initial state
      currentJob: null,
      cart: [],
      checkoutInfo: null,
      orders: [],
      quotes: [],

      // Job actions
      createJob: () => {
        set({
          currentJob: {
            id: crypto.randomUUID(),
            status: 'draft',
            items: [],
            createdAt: new Date(),
            updatedAt: new Date(),
          },
        });
      },

      addFilesToJob: (files) => {
        const { currentJob } = get();

        if (!currentJob) {
          const newJob: Job = {
            id: crypto.randomUUID(),
            status: 'draft',
            items: [],
            createdAt: new Date(),
            updatedAt: new Date(),
          };

          const newItems: JobItem[] = files.map((file) => ({
            id: crypto.randomUUID(),
            file,
            config: {
              materialId: 'PLA',
              color: 'White',
              infillPercent: 20,
              infillOptionId: null,
              precisionId: '2',
              precisionOptionId: null,
              quantity: 1,
              applicationCategoryId: null,
              subApplicationId: null,
              selectedProcessKey: null,
            },
            viewer: {
              units: 'mm' as UnitType,
              lastOrientation: 'FRONT',
              isWireframe: false,
            },
            revision: 1,
            existsInLibrary: false,
            addedAt: new Date(),
          }));

          set({
            currentJob: {
              ...newJob,
              items: newItems,
              status: 'configuring',
            },
          });
        } else {
          const newItems: JobItem[] = files.map((file) => ({
            id: crypto.randomUUID(),
            file,
            config: {
              materialId: 'PLA',
              color: 'White',
              infillPercent: 20,
              infillOptionId: null,
              precisionId: '2',
              precisionOptionId: null,
              quantity: 1,
              applicationCategoryId: null,
              subApplicationId: null,
              selectedProcessKey: null,
            },
            viewer: {
              units: 'mm' as UnitType,
              lastOrientation: 'FRONT',
              isWireframe: false,
            },
            revision: 1,
            existsInLibrary: false,
            addedAt: new Date(),
          }));

          set({
            currentJob: {
              ...currentJob,
              items: [...currentJob.items, ...newItems],
              status: 'configuring',
              updatedAt: new Date(),
            },
          });
        }
      },

      removeFileFromJob: (itemId) => {
        const { currentJob } = get();
        if (!currentJob) return;

        // Revoke the blob URL to prevent memory leaks
        const itemToRemove = currentJob.items.find((item) => item.id === itemId || item.file.id === itemId);
        if (itemToRemove && itemToRemove.file.url && itemToRemove.file.url.startsWith('blob:')) {
          URL.revokeObjectURL(itemToRemove.file.url);
        }

        // Delete from local IndexedDB cache to prevent cache leak
        if (itemToRemove) {
          LocalFileCache.deleteFile(itemToRemove.file.id).catch(console.warn);
        } else {
          LocalFileCache.deleteFile(itemId).catch(console.warn);
        }

        set({
          currentJob: {
            ...currentJob,
            items: currentJob.items.filter((item) => item.id !== itemId && item.file.id !== itemId),
            updatedAt: new Date(),
          },
        });
      },

      updateItemConfig: (itemId, config) => {
        const { currentJob } = get();
        if (!currentJob) return;

        set({
          currentJob: {
            ...currentJob,
            items: currentJob.items.map((item) => {
              if (item.file.id !== itemId && item.id !== itemId) return item;
              const next = { ...item, config: { ...item.config, ...config } };
              // A price belongs to the exact configuration it was calculated
              // for: the order is built from that quote line (its quantity,
              // material, ...). Any real change to a priced part makes the
              // price stale, so the part goes back to "Still configuring"
              // until it is recalculated (#343).
              if (item.pricing && priceInputsChanged(item.config, config)) {
                next.pricing = undefined;
                next.previousTotalPrice = item.pricing.totalPrice;
              }
              return next;
            }),
            updatedAt: new Date(),
          },
        });
      },

      updateItemViewer: (itemId, viewer) => {
        const { currentJob } = get();
        if (!currentJob) return;

        set({
          currentJob: {
            ...currentJob,
            items: currentJob.items.map((item) =>
              item.id === itemId
                ? { ...item, viewer: { ...item.viewer, ...viewer } }
                : item
            ),
            updatedAt: new Date(),
          },
        });
      },

      updateItemComments: (itemId, comments) => {
        const { currentJob } = get();
        if (!currentJob) return;

        set({
          currentJob: {
            ...currentJob,
            items: currentJob.items.map((item) =>
              item.id === itemId
                ? { ...item, comments }
                : item
            ),
            updatedAt: new Date(),
          },
        });
      },

      calculateItemPricing: async (itemId) => {
        const { currentJob } = get();
        if (!currentJob) return;

        const item = currentJob.items.find((i) => i.id === itemId);
        if (!item) return;

        let pricing: MockPricing | null;
        try {
          pricing = await calculateRealPricing(item.file, item.config);
        } catch (err) {
          // The AxiosError object alone requires expanding in DevTools to
          // find the actual reason (response.data.detail) — every prior
          // investigation of one of these failures needed a live repro
          // just to learn what pricing.py actually rejected. Print it
          // directly instead so the real cause is visible in a plain
          // console line, copy-pasteable without expanding anything.
          const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
          console.error(
            `Failed to price "${item.file.name}" (materialId="${item.config.materialId}", processId="${item.config.selectedProcessKey}"): ${
              detail ? JSON.stringify(detail) : (err as Error)?.message ?? err
            }`
          );
          return;
        }
        if (!pricing) return;

        // Re-read state in case it changed while the request was in flight.
        const latest = get().currentJob;
        if (!latest) return;

        set({
          currentJob: {
            ...latest,
            items: latest.items.map((i) =>
              i.id === itemId ? { ...i, pricing } : i
            ),
            updatedAt: new Date(),
          },
        });
      },

      updateItemPricing: (itemId, { unitPrice, totalPrice }) => {
        const { currentJob } = get();
        if (!currentJob) return;

        set({
          currentJob: {
            ...currentJob,
            items: currentJob.items.map((i) =>
              i.id === itemId
                ? {
                  ...i,
                  pricing: {
                    // keep any existing breakdown fields; only overwrite unit/total
                    ...(i.pricing ?? { breakdown: { materialCost: 0, printingCost: 0, finishingCost: 0 }, estimatedDays: 3 }),
                    unitPrice,
                    totalPrice,
                  },
                }
                : i
            ),
            updatedAt: new Date(),
          },
        });
      },

      clearJob: () => {
        const { currentJob } = get();
        if (currentJob) {
          currentJob.items.forEach((item) => {
            if (item.file.url && item.file.url.startsWith('blob:')) {
              URL.revokeObjectURL(item.file.url);
            }
          });
        }
        set({ currentJob: null });
      },

      setCurrentJob: (job) => {
        const { currentJob } = get();
        if (currentJob) {
          currentJob.items.forEach((item) => {
            if (item.file.url && item.file.url.startsWith('blob:')) {
              const stillExists = job ? job.items.some((newItem) => newItem.file.url === item.file.url) : false;
              if (!stillExists) {
                URL.revokeObjectURL(item.file.url);
              }
            }
          });
        }
        set({ currentJob: job });
      },

      updateFileInJob: (itemId, fileUpdate) => {
        const { currentJob } = get();
        if (!currentJob) return;
        set({
          currentJob: {
            ...currentJob,
            items: currentJob.items.map((item) =>
              (item.file.id === itemId || item.id === itemId)
                ? { ...item, file: { ...item.file, ...fileUpdate } }
                : item
            ),
            updatedAt: new Date(),
          },
        });
      },

      swapFileIdInJob: (itemId, newUploadedFileId, originalFileId, newFileUrl) => {
        console.info(
          `[Optimise Model] Swapping file ID on item ${itemId}: ${originalFileId} → ${newUploadedFileId}`
        );
        const { currentJob } = get();
        if (!currentJob) return;
        set({
          currentJob: {
            ...currentJob,
            items: currentJob.items.map((item) =>
              (item.file.id === itemId || item.id === itemId)
                ? {
                    ...item,
                    // file.url is what calculateRealPricing() uses as uploadedFileId.
                    // file.id synced for consistency (removeFileFromJob / updateFileInJob
                    // both match by file.id OR item.id).
                    // The rotated file's link: pricing looks files up by link.
                    file: { ...item.file, id: newUploadedFileId, url: newFileUrl || newUploadedFileId },
                    config: { ...item.config, fileUrl: newFileUrl || item.config.fileUrl },
                    // Clear stale pricing — the rotated mesh will produce different
                    // slicer output; the user must Confirm → Calculate to get a
                    // fresh price. Null here prevents addToCart from using the old price.
                    pricing: undefined,
                    previousTotalPrice: item.pricing?.totalPrice ?? item.previousTotalPrice,
                    // slicer data is now stale too — clear it so hasCalculatedOnceRef
                    // resets correctly and the card shows "Calculate" not "Recalculate".
                    // file.slicer is part of AnalyzedFile; reset via file patch above.
                  }
                : item
            ),
            updatedAt: new Date(),
          },
        });
      },

      // Cart actions
      addToCart: (itemIds) => {
        const { currentJob, cart } = get();
        if (!currentJob) return;

        const itemsToAdd = currentJob.items.filter((item) => itemIds.includes(item.id));

        // Pricing must already be computed (via calculateItemPricing) before an item can
        // be added to cart — we can't await a real price lookup synchronously here, and we
        // no longer fabricate one client-side.
        const newCartItems: CartItem[] = itemsToAdd
          .filter((item) => {
            if (!item.pricing) {
              console.warn(`Skipping "${item.file.name}" — not yet priced.`);
              return false;
            }
            return true;
          })
          .map((item) => {
            const pricing = item.pricing!;
            return {
              jobItemId: item.id,
              jobItem: {
                ...item,
                pricing,
              },
              quantity: item.config.quantity,
              unitPrice: pricing.unitPrice,
              totalPrice: pricing.totalPrice,
              addedToCartAt: new Date(),
            };
          });

        // Filter out duplicates
        const existingIds = cart.map((c) => c.jobItemId);
        const filteredNew = newCartItems.filter(
          (item) => !existingIds.includes(item.jobItemId)
        );

        set({ cart: [...cart, ...filteredNew] });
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
        return get().cart.reduce((sum, item) => sum + item.totalPrice, 0);
      },

      // Checkout actions
      setCheckoutInfo: (info) => {
        set((state) => ({
          checkoutInfo: { ...state.checkoutInfo, ...info },
        }));
      },

      placeOrderWithCheckout: (info, serverDeliveryCost = 0) => {
        const { cart, checkoutInfo } = get();
        const mergedCheckout = { ...checkoutInfo, ...info };

        if (cart.length === 0 || !mergedCheckout?.customer || !mergedCheckout?.delivery) {
          return null;
        }

        const subtotal = cart.reduce((sum, item) => sum + item.totalPrice, 0);
        const tax = subtotal * GST_RATE;
        // The server's weight-based charge, never a flat ₹150 (#558, #571).
        const deliveryCost = mergedCheckout.delivery.method === 'courier' ? serverDeliveryCost : 0;
        const total = subtotal + tax + deliveryCost;

        const order: Order = {
          id: crypto.randomUUID(),
          orderNumber: generateOrderNumber(),
          items: cart,
          customer: mergedCheckout.customer,
          delivery: mergedCheckout.delivery,
          payment: mergedCheckout.payment || { method: 'bank_transfer' },
          notes: mergedCheckout.notes || '',
          status: 'placed',
          subtotal,
          tax,
          deliveryCost,
          total,
          placedAt: new Date(),
          statusHistory: [{ status: 'placed', timestamp: new Date() }],
        };

        set((state) => ({
          orders: [...state.orders, order],
          cart: [],
          checkoutInfo: null,
          currentJob: null,
        }));

        return order;
      },

      placeOrder: () => {
        const { cart, checkoutInfo } = get();

        if (cart.length === 0 || !checkoutInfo?.customer || !checkoutInfo?.delivery) {
          return null;
        }

        const subtotal = cart.reduce((sum, item) => sum + item.totalPrice, 0);
        const tax = subtotal * GST_RATE;
        // Delivery is priced by the server from weight (#558, #571); this
        // local copy has no server figure, so it doesn't invent one.
        const deliveryCost = 0;
        const total = subtotal + tax + deliveryCost;

        const order: Order = {
          id: crypto.randomUUID(),
          orderNumber: generateOrderNumber(),
          items: cart,
          customer: checkoutInfo.customer,
          delivery: checkoutInfo.delivery,
          payment: checkoutInfo.payment || { method: 'bank_transfer' },
          notes: checkoutInfo.notes || '',
          status: 'placed',
          subtotal,
          tax,
          deliveryCost,
          total,
          placedAt: new Date(),
          statusHistory: [
            { status: 'placed', timestamp: new Date() },
          ],
        };

        set((state) => ({
          orders: [...state.orders, order],
          cart: [],
          checkoutInfo: null,
          currentJob: null,
        }));

        return order;
      },

      // Quote actions
      approveQuote: (quoteId) => {
        set((state) => ({
          quotes: state.quotes.map((q) =>
            q.id === quoteId ? { ...q, status: 'approved' as const } : q
          ),
        }));
      },

      rejectQuote: (quoteId) => {
        set((state) => ({
          quotes: state.quotes.map((q) =>
            q.id === quoteId ? { ...q, status: 'rejected' as const } : q
          ),
        }));
      },
      
      reset: () => {
        set({
          currentJob: null,
          cart: [],
          checkoutInfo: null,
          orders: [],
          quotes: [],
        });
      },
    }),
    {
      name: 'fracktal-customer-store',
      storage: hybridStorage,
      version: 2,
      migrate: (persistedState: unknown) => ({
        ...(persistedState as object),
        cart: [],
      }),
      partialize: (state) => ({
        // Don't persist currentJob since blob URLs expire
        // currentJob: state.currentJob,
        cart: state.cart,
        orders: state.orders,
        quotes: state.quotes,
      }),
    }
  )
);

import { useCustomerAuthStore, shouldClearCustomerWork } from './authStore';

// Listen for logouts and reset the store securely (an expired session keeps
// the work for the same customer's next login; see shouldClearCustomerWork)
useCustomerAuthStore.subscribe((state, prevState) => {
  if (shouldClearCustomerWork(state, prevState)) {
    useCustomerJobStore.getState().reset();
  }
});
