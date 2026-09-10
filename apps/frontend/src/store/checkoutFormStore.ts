import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { CustomerInfo, DeliveryInfo, PaymentInfo } from '@/types/customer';

// Fixes issue #159 ("checkout state is lost when navigating back to home
// without placing an order"): CheckoutPage.tsx previously held customer/
// delivery/payment/notes as plain useState -- ordinary, unavoidable React
// behavior wipes that the moment the component unmounts, which is exactly
// what happens on any navigation away from /checkout. Lifting it into a
// persisted store (same pattern customerJobStore.ts already uses for
// cart/orders/quotes) means stepping away to check something on the home
// page and coming back no longer means retyping name/email/phone/address
// from scratch.
//
// Deliberately excludes `password` -- CheckoutPage keeps that as its own
// local, never-persisted state; a raw password should never sit in
// localStorage even transiently, persisted-draft convenience or not.

const DEFAULT_CUSTOMER: CustomerInfo = { fullName: '', company: '', email: '', phone: '' };
const DEFAULT_DELIVERY: DeliveryInfo = {
  method: 'pickup',
  address: { line1: '', line2: '', city: '', state: '', postalCode: '', country: 'India' },
};
const DEFAULT_PAYMENT: PaymentInfo = { method: 'bank_transfer' };

interface CheckoutFormState {
  customer: CustomerInfo;
  delivery: DeliveryInfo;
  payment: PaymentInfo;
  notes: string;
  createAccount: boolean;
}

interface CheckoutFormActions {
  setCustomer: (customer: CustomerInfo) => void;
  setDelivery: (delivery: DeliveryInfo) => void;
  setPayment: (payment: PaymentInfo) => void;
  setNotes: (notes: string) => void;
  setCreateAccount: (createAccount: boolean) => void;
  /** Populate customer info from authenticated user profile */
  populateFromUser: (user: { name?: string; email?: string; phone?: string; company?: string }) => void;
  /** Called after a successful order placement so the next, unrelated
   * checkout doesn't inherit this one's details. */
  reset: () => void;
}

export const useCheckoutFormStore = create<CheckoutFormState & CheckoutFormActions>()(
  persist(
    (set) => ({
      customer: DEFAULT_CUSTOMER,
      delivery: DEFAULT_DELIVERY,
      payment: DEFAULT_PAYMENT,
      notes: '',
      createAccount: false,
      setCustomer: (customer) => set({ customer }),
      setDelivery: (delivery) => set({ delivery }),
      setPayment: (payment) => set({ payment }),
      setNotes: (notes) => set({ notes }),
      setCreateAccount: (createAccount) => set({ createAccount }),
      populateFromUser: (user) => set((state) => ({
        customer: {
          fullName: user.name || state.customer.fullName,
          email: user.email || state.customer.email,
          phone: user.phone || state.customer.phone,
          company: user.company || state.customer.company,
        },
      })),
      reset: () => set({
        customer: DEFAULT_CUSTOMER,
        delivery: DEFAULT_DELIVERY,
        payment: DEFAULT_PAYMENT,
        notes: '',
        createAccount: false,
      }),
    }),
    {
      name: 'fracktal-checkout-form',
    }
  )
);
