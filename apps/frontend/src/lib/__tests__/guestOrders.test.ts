import { describe, it, expect, beforeEach } from 'vitest';
import { addGuestOrderId, getGuestOrderIds, guestOrderIdsQueryParam } from '../guestOrders';

describe('guestOrders helper', () => {
  beforeEach(() => {
    sessionStorage.clear();
  });

  it('returns an empty array when no guest order IDs are stored', () => {
    expect(getGuestOrderIds()).toEqual([]);
    expect(guestOrderIdsQueryParam()).toBe('');
  });

  it('stores and retrieves a guest order ID', () => {
    addGuestOrderId('order-123');
    expect(getGuestOrderIds()).toEqual(['order-123']);
    expect(guestOrderIdsQueryParam()).toBe('&ids=order-123');
  });

  it('deduplicates and prepends newly added order IDs', () => {
    addGuestOrderId('order-1');
    addGuestOrderId('order-2');
    addGuestOrderId('order-1');
    expect(getGuestOrderIds()).toEqual(['order-1', 'order-2']);
    expect(guestOrderIdsQueryParam()).toBe('&ids=order-1,order-2');
  });

  it('handles invalid or corrupted data in sessionStorage gracefully', () => {
    sessionStorage.setItem('fracktal-guest-order-ids', 'invalid-json');
    expect(getGuestOrderIds()).toEqual([]);
    expect(guestOrderIdsQueryParam()).toBe('');
  });

  it('caps the tracked orders list to MAX_TRACKED (50)', () => {
    for (let i = 0; i < 60; i++) {
      addGuestOrderId(`order-${i}`);
    }
    const stored = getGuestOrderIds();
    expect(stored.length).toBe(50);
    expect(stored[0]).toBe('order-59');
  });
});
