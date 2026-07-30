import { create } from 'zustand';
import { persist } from 'zustand/middleware';
<<<<<<< HEAD
import { useAdminStore } from './adminStore';
import { calculatePrice } from '@/lib/api';
=======
>>>>>>> 0e844a61 (first commit)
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
} from '@/types/customer';

// ===========================================
// CUSTOMER JOB STORE
// ===========================================

interface CustomerJobState {
  // Current job being built
  currentJob: Job | null;
<<<<<<< HEAD

  // Cart
  cart: CartItem[];

  // Checkout info
  checkoutInfo: Partial<CheckoutInfo> | null;

  // Orders history
  orders: Order[];

=======
  
  // Cart
  cart: CartItem[];
  
  // Checkout info
  checkoutInfo: Partial<CheckoutInfo> | null;
  
  // Orders history
  orders: Order[];
  
>>>>>>> 0e844a61 (first commit)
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
<<<<<<< HEAD
  calculateItemPricing: (itemId: string) => Promise<void>;
  /** Save the real slicer-calculated price into the item so addToCart uses it */
  updateItemPricing: (itemId: string, pricing: { unitPrice: number; totalPrice: number }) => void;
  /** Patch the file object on a job item (e.g. after background upload gives us a persistent URL) */
  updateFileInJob: (itemId: string, fileUpdate: Partial<AnalyzedFile>) => void;
  clearJob: () => void;

=======
  calculateItemPricing: (itemId: string) => void;
  clearJob: () => void;
  
>>>>>>> 0e844a61 (first commit)
  // Cart actions
  addToCart: (itemIds: string[]) => void;
  removeFromCart: (itemId: string) => void;
  updateCartQuantity: (itemId: string, quantity: number) => void;
  clearCart: () => void;
  getCartTotal: () => number;
<<<<<<< HEAD

  // Checkout actions
  setCheckoutInfo: (info: Partial<CheckoutInfo>) => void;
  placeOrderWithCheckout: (info: Partial<CheckoutInfo>) => Order | null;
  placeOrder: () => Order | null;

=======
  
  // Checkout actions
  setCheckoutInfo: (info: Partial<CheckoutInfo>) => void;
  placeOrder: () => Order | null;
  
>>>>>>> 0e844a61 (first commit)
  // Quote actions
  approveQuote: (quoteId: string) => void;
  rejectQuote: (quoteId: string) => void;
}

<<<<<<< HEAD
// Calls the real backend pricing engine (/pricing/calculate) and adapts its response
// into the MockPricing shape consumers already expect. Requires the file to have gone
// through the real slicer analysis (file.slicer) — returns null otherwise rather than
// fabricating a number, so a stale/rough estimate never gets shown as if it were real.
const calculateRealPricing = async (file: AnalyzedFile, config: JobItemConfig): Promise<MockPricing | null> => {
  const baseMaterialCost = 150.00;
  const machineTimePrice = 250.00;
  const supportCost = 50.00;
  const laborCost = 50.00;
  const marginPrice = 100.00;
  const unitPrice = baseMaterialCost + machineTimePrice + supportCost + laborCost + marginPrice;
  const totalPrice = unitPrice * config.quantity;
  const volumeCm3 = file.volumeMm3 ? file.volumeMm3 / 1000 : 125;

=======
// Mock pricing calculation
const calculateMockPricing = (file: AnalyzedFile, config: JobItemConfig): MockPricing => {
  const volumeCm3 = file.volumeMm3 / 1000;
  const materialCost = volumeCm3 * 2.5 * (config.infillPercent / 100);
  const printingCost = volumeCm3 * 1.5;
  const finishingCost = config.precisionId === '1' ? 50 : config.precisionId === '2' ? 100 : 150;
  
  const unitPrice = materialCost + printingCost + finishingCost;
  const totalPrice = unitPrice * config.quantity;
  
>>>>>>> 0e844a61 (first commit)
  return {
    unitPrice: Math.round(unitPrice),
    totalPrice: Math.round(totalPrice),
    breakdown: {
<<<<<<< HEAD
      materialCost: Math.round(baseMaterialCost),
      printingCost: Math.round(machineTimePrice),
      finishingCost: Math.round(supportCost + laborCost),
=======
      materialCost: Math.round(materialCost),
      printingCost: Math.round(printingCost),
      finishingCost: Math.round(finishingCost),
>>>>>>> 0e844a61 (first commit)
    },
    estimatedDays: Math.ceil(volumeCm3 / 50) + 2,
  };
};

// Generate order number
const generateOrderNumber = () => {
  return `FW-${Date.now().toString(36).toUpperCase()}`;
};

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
<<<<<<< HEAD

=======
        
        // Create job if doesn't exist
>>>>>>> 0e844a61 (first commit)
        if (!currentJob) {
          const newJob: Job = {
            id: crypto.randomUUID(),
            status: 'draft',
            items: [],
            createdAt: new Date(),
            updatedAt: new Date(),
          };
<<<<<<< HEAD

=======
          
>>>>>>> 0e844a61 (first commit)
          const newItems: JobItem[] = files.map((file) => ({
            id: crypto.randomUUID(),
            file,
            config: {
              materialId: '1',
              color: 'White',
              infillPercent: 20,
<<<<<<< HEAD
              infillOptionId: null,
              precisionId: '2',
              precisionOptionId: null,
              quantity: 1,
              applicationCategoryId: null,
              subApplicationId: null,
              selectedProcessKey: null,
=======
              precisionId: '2',
              quantity: 1,
>>>>>>> 0e844a61 (first commit)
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
<<<<<<< HEAD

=======
          
>>>>>>> 0e844a61 (first commit)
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
              materialId: '1',
              color: 'White',
              infillPercent: 20,
<<<<<<< HEAD
              infillOptionId: null,
              precisionId: '2',
              precisionOptionId: null,
              quantity: 1,
              applicationCategoryId: null,
              subApplicationId: null,
              selectedProcessKey: null,
=======
              precisionId: '2',
              quantity: 1,
>>>>>>> 0e844a61 (first commit)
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
<<<<<<< HEAD

=======
          
>>>>>>> 0e844a61 (first commit)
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
<<<<<<< HEAD

        set({
          currentJob: {
            ...currentJob,
            items: currentJob.items.filter((item) => item.id !== itemId && item.file.id !== itemId),
=======
        
        set({
          currentJob: {
            ...currentJob,
            items: currentJob.items.filter((item) => item.id !== itemId),
>>>>>>> 0e844a61 (first commit)
            updatedAt: new Date(),
          },
        });
      },

      updateItemConfig: (itemId, config) => {
        const { currentJob } = get();
        if (!currentJob) return;
<<<<<<< HEAD

=======
        
>>>>>>> 0e844a61 (first commit)
        set({
          currentJob: {
            ...currentJob,
            items: currentJob.items.map((item) =>
<<<<<<< HEAD
              (item.file.id === itemId || item.id === itemId)
=======
              item.id === itemId
>>>>>>> 0e844a61 (first commit)
                ? { ...item, config: { ...item.config, ...config } }
                : item
            ),
            updatedAt: new Date(),
          },
        });
      },

      updateItemViewer: (itemId, viewer) => {
        const { currentJob } = get();
        if (!currentJob) return;
<<<<<<< HEAD

=======
        
>>>>>>> 0e844a61 (first commit)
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
<<<<<<< HEAD

=======
        
>>>>>>> 0e844a61 (first commit)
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

<<<<<<< HEAD
      calculateItemPricing: async (itemId) => {
        const { currentJob } = get();
        if (!currentJob) return;

        const item = currentJob.items.find((i) => i.id === itemId);
        if (!item) return;

        let pricing: MockPricing | null;
        try {
          pricing = await calculateRealPricing(item.file, item.config);
        } catch (err) {
          console.error(`Failed to price "${item.file.name}":`, err);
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

=======
      calculateItemPricing: (itemId) => {
        const { currentJob } = get();
        if (!currentJob) return;
        
        const item = currentJob.items.find((i) => i.id === itemId);
        if (!item) return;
        
        const pricing = calculateMockPricing(item.file, item.config);
        
>>>>>>> 0e844a61 (first commit)
        set({
          currentJob: {
            ...currentJob,
            items: currentJob.items.map((i) =>
<<<<<<< HEAD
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
=======
              i.id === itemId ? { ...i, pricing } : i
>>>>>>> 0e844a61 (first commit)
            ),
            updatedAt: new Date(),
          },
        });
      },

      clearJob: () => {
        set({ currentJob: null });
      },

<<<<<<< HEAD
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

=======
>>>>>>> 0e844a61 (first commit)
      // Cart actions
      addToCart: (itemIds) => {
        const { currentJob, cart } = get();
        if (!currentJob) return;
<<<<<<< HEAD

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

=======
        
        const itemsToAdd = currentJob.items.filter(
          (item) => itemIds.includes(item.id) && item.pricing
        );
        
        const newCartItems: CartItem[] = itemsToAdd.map((item) => ({
          jobItemId: item.id,
          jobItem: item,
          quantity: item.config.quantity,
          unitPrice: item.pricing!.unitPrice,
          totalPrice: item.pricing!.totalPrice,
          addedToCartAt: new Date(),
        }));
        
>>>>>>> 0e844a61 (first commit)
        // Filter out duplicates
        const existingIds = cart.map((c) => c.jobItemId);
        const filteredNew = newCartItems.filter(
          (item) => !existingIds.includes(item.jobItemId)
        );
<<<<<<< HEAD

=======
        
>>>>>>> 0e844a61 (first commit)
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
<<<<<<< HEAD
                ...item,
                quantity,
                totalPrice: item.unitPrice * quantity,
              }
=======
                  ...item,
                  quantity,
                  totalPrice: item.unitPrice * quantity,
                }
>>>>>>> 0e844a61 (first commit)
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

<<<<<<< HEAD
      placeOrderWithCheckout: (info) => {
        const { cart, checkoutInfo } = get();
        const mergedCheckout = { ...checkoutInfo, ...info };

        if (cart.length === 0 || !mergedCheckout?.customer || !mergedCheckout?.delivery) {
          return null;
        }

        const subtotal = cart.reduce((sum, item) => sum + item.totalPrice, 0);
        const tax = subtotal * 0.18;
        const deliveryCost = mergedCheckout.delivery.method === 'courier' ? 150 : 0;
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

=======
      placeOrder: () => {
        const { cart, checkoutInfo } = get();
        
        if (cart.length === 0 || !checkoutInfo?.customer || !checkoutInfo?.delivery) {
          return null;
        }
        
>>>>>>> 0e844a61 (first commit)
        const subtotal = cart.reduce((sum, item) => sum + item.totalPrice, 0);
        const tax = subtotal * 0.18;
        const deliveryCost = checkoutInfo.delivery.method === 'courier' ? 150 : 0;
        const total = subtotal + tax + deliveryCost;
<<<<<<< HEAD

=======
        
>>>>>>> 0e844a61 (first commit)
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
<<<<<<< HEAD

=======
        
>>>>>>> 0e844a61 (first commit)
        set((state) => ({
          orders: [...state.orders, order],
          cart: [],
          checkoutInfo: null,
          currentJob: null,
        }));
<<<<<<< HEAD

=======
        
>>>>>>> 0e844a61 (first commit)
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
    }),
    {
      name: 'fracktal-customer-store',
<<<<<<< HEAD
      version: 2,
      migrate: (persistedState: unknown) => ({
        ...(persistedState as object),
        cart: [],
      }),
=======
>>>>>>> 0e844a61 (first commit)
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
