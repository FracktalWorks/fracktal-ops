import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { useAdminStore } from './adminStore';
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
  calculateItemPricing: (itemId: string) => void;
  /** Save the real slicer-calculated price into the item so addToCart uses it */
  updateItemPricing: (itemId: string, pricing: { unitPrice: number; totalPrice: number }) => void;
  /** Patch the file object on a job item (e.g. after background upload gives us a persistent URL) */
  updateFileInJob: (itemId: string, fileUpdate: Partial<AnalyzedFile>) => void;
  clearJob: () => void;
  
  // Cart actions
  addToCart: (itemIds: string[]) => void;
  removeFromCart: (itemId: string) => void;
  updateCartQuantity: (itemId: string, quantity: number) => void;
  clearCart: () => void;
  getCartTotal: () => number;
  
  // Checkout actions
  setCheckoutInfo: (info: Partial<CheckoutInfo>) => void;
  placeOrderWithCheckout: (info: Partial<CheckoutInfo>) => Order | null;
  placeOrder: () => Order | null;
  
  // Quote actions
  approveQuote: (quoteId: string) => void;
  rejectQuote: (quoteId: string) => void;
}

// Mock pricing calculation
const calculateMockPricing = (file: AnalyzedFile, config: JobItemConfig): MockPricing => {
  const volumeCm3 = file.volumeMm3 / 1000;
  const material = useAdminStore.getState().materials.find((m) => m.id === config.materialId);
  const density = material?.density ?? 1.24;
  const pricePerGram = material?.pricePerGram ?? 8;

  const safeInfill = Math.min(100, Math.max(0, config.infillPercent || 0));
  const infillFactor = 0.2 + (safeInfill / 100) * 0.8;
  const massGrams = volumeCm3 * density * infillFactor;

  const normalizedColor = (config.color || 'White').trim().toLowerCase();
  let colorMult = 1.08;
  if (normalizedColor === 'black' || normalizedColor === 'gray' || normalizedColor === 'grey') {
    colorMult = 1.04;
  } else if (normalizedColor === 'white' || normalizedColor === 'clear') {
    colorMult = 1;
  } else if (normalizedColor === 'red' || normalizedColor === 'blue' || normalizedColor === 'green') {
    colorMult = 1.06;
  }

  const materialCost = massGrams * pricePerGram * colorMult;

  // print hours cost ₹100.00/hr
  const printTimeHours = volumeCm3 * 0.12 * (0.5 + safeInfill / 200);
  const printingCost = printTimeHours * 100;

  const finishingCost = 20;
  const quantityEfficiency = Math.max(0.8, 1 - Math.log2(config.quantity + 1) * 0.025);
  const setupFee = 18;

  const rawUnitPrice = (materialCost + printingCost + finishingCost) * quantityEfficiency + setupFee;
  // Minimum operational cost: ₹100.00
  const unitPrice = Math.max(100, rawUnitPrice);
  const totalPrice = unitPrice * config.quantity;
  
  return {
    unitPrice: Math.round(unitPrice),
    totalPrice: Math.round(totalPrice),
    breakdown: {
      materialCost: Math.round(materialCost),
      printingCost: Math.round(printingCost),
      finishingCost: Math.round(finishingCost),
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
              materialId: '1',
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
              materialId: '1',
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
        
        set({
          currentJob: {
            ...currentJob,
            items: currentJob.items.filter((item) => item.id !== itemId),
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
            items: currentJob.items.map((item) =>
              (item.file.id === itemId || item.id === itemId)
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

      calculateItemPricing: (itemId) => {
        const { currentJob } = get();
        if (!currentJob) return;
        
        const item = currentJob.items.find((i) => i.id === itemId);
        if (!item) return;
        
        const pricing = calculateMockPricing(item.file, item.config);
        
        set({
          currentJob: {
            ...currentJob,
            items: currentJob.items.map((i) =>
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
        set({ currentJob: null });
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

      // Cart actions
      addToCart: (itemIds) => {
        const { currentJob, cart } = get();
        if (!currentJob) return;
        
        const itemsToAdd = currentJob.items.filter((item) => itemIds.includes(item.id));
        
        const newCartItems: CartItem[] = itemsToAdd.map((item) => {
          const pricing = item.pricing ?? calculateMockPricing(item.file, item.config);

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
        
        const subtotal = cart.reduce((sum, item) => sum + item.totalPrice, 0);
        const tax = subtotal * 0.18;
        const deliveryCost = checkoutInfo.delivery.method === 'courier' ? 150 : 0;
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
    }),
    {
      name: 'fracktal-customer-store',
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
