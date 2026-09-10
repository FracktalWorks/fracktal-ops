import { describe, it, expect, beforeEach } from 'vitest';
import { useCheckoutFormStore } from '../checkoutFormStore';

// Regression test for issue #159 ("checkout state is lost when navigating
// back to home without placing order"). The store itself is the fix --
// CheckoutPage.tsx used to hold customer/delivery/payment/notes as plain
// useState, which React discards on every unmount (i.e. on any navigation
// away from /checkout). Moving that state here means it survives a
// component remount, which is what these tests actually simulate: writing
// via the store's actions, then reading via a FRESH call to
// useCheckoutFormStore.getState() (standing in for a newly-mounted
// CheckoutPage instance reading the same persisted store).

describe('checkoutFormStore', () => {
  beforeEach(() => {
    useCheckoutFormStore.getState().reset();
  });

  it('survives a simulated remount (state read via a fresh getState() call)', () => {
    useCheckoutFormStore.getState().setCustomer({
      fullName: 'Jane Doe', company: '', email: 'jane@example.com', phone: '9876543210',
    });
    useCheckoutFormStore.getState().setDelivery({
      method: 'courier',
      address: { line1: '221B Baker St', line2: '', city: 'Chennai', state: 'TN', postalCode: '600001', country: 'India' },
    });
    useCheckoutFormStore.getState().setNotes('Please call before delivery');

    // Simulates CheckoutPage unmounting and remounting -- a brand-new
    // getState() call, not the same in-memory reference the setters above
    // were called through.
    const rehydrated = useCheckoutFormStore.getState();

    expect(rehydrated.customer.fullName).toBe('Jane Doe');
    expect(rehydrated.customer.email).toBe('jane@example.com');
    expect(rehydrated.delivery.method).toBe('courier');
    expect(rehydrated.delivery.address?.city).toBe('Chennai');
    expect(rehydrated.notes).toBe('Please call before delivery');
  });

  it('reset() clears the draft back to defaults (so the next unrelated checkout starts fresh)', () => {
    useCheckoutFormStore.getState().setCustomer({
      fullName: 'Jane Doe', company: '', email: 'jane@example.com', phone: '9876543210',
    });
    useCheckoutFormStore.getState().setCreateAccount(true);

    useCheckoutFormStore.getState().reset();

    const state = useCheckoutFormStore.getState();
    expect(state.customer).toEqual({ fullName: '', company: '', email: '', phone: '' });
    expect(state.createAccount).toBe(false);
  });

  it('never exposes a password field -- that stays local to CheckoutPage by design', () => {
    const state = useCheckoutFormStore.getState();
    expect(state).not.toHaveProperty('password');
  });

  it('populateFromUser fills customer info from user object', () => {
    useCheckoutFormStore.getState().populateFromUser({
      name: 'Alice Smith',
      email: 'alice@example.com',
      phone: '9876543210',
      company: 'Acme Corp',
    });

    const state = useCheckoutFormStore.getState();
    expect(state.customer.fullName).toBe('Alice Smith');
    expect(state.customer.email).toBe('alice@example.com');
    expect(state.customer.phone).toBe('9876543210');
    expect(state.customer.company).toBe('Acme Corp');
  });
});
