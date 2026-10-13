import { describe, it, expect, beforeEach } from 'vitest';
import { useCustomerJobStore, priceInputsChanged } from '../customerJobStore';

// #343: a price belongs to the exact configuration it was calculated for.
// The order is built from that quote line (its quantity, material, ...), so
// any change to a priced part must make the price stale, never keep it.
const priced = {
  id: 'p1',
  file: { id: 'p1', name: 'gear.stl', url: 'https://x/api/files/quote/a.stl', analysisStatus: 'ready' },
  config: { materialId: 'pla', color: 'Black', infillPercent: 20, precisionOptionId: 'std', quantity: 1, selectedProcessKey: 'FDM' },
  pricing: { unitPrice: 120, totalPrice: 120, quoteLineId: 'ql-1', dfmVerdict: 'pass', breakdown: {}, estimatedDays: 2 },
  viewer: {}, revision: 1, existsInLibrary: false, addedAt: new Date(),
};

const item = () => useCustomerJobStore.getState().currentJob!.items[0] as any;

describe('price invalidation on change (#343)', () => {
  beforeEach(() => {
    useCustomerJobStore.setState({ currentJob: { id: 'j1', items: [structuredClone(priced)], updatedAt: new Date() } as any });
  });

  it.each([
    ['quantity', { quantity: 10 }],
    ['material', { materialId: 'petg' }],
    ['colour', { color: 'Red' }],
    ['infill', { infillPercent: 40 }],
    ['precision', { precisionOptionId: 'fine' }],
    ['rotation', { rotationXDeg: 90 }],
  ])('changing %s drops the price and keeps it only as the previous price', (_, change) => {
    useCustomerJobStore.getState().updateItemConfig('p1', change as any);
    expect(item().pricing).toBeUndefined();
    expect(item().previousTotalPrice).toBe(120);
  });

  it('setting a value to what it already is keeps the price', () => {
    useCustomerJobStore.getState().updateItemConfig('p1', { quantity: 1, color: 'Black' } as any);
    expect(item().pricing.quoteLineId).toBe('ql-1');
  });

  it('non-price fields (labels, file link, review flags) keep the price', () => {
    useCustomerJobStore.getState().updateItemConfig('p1', {
      applicationCategoryId: 'prototype',
      fileUrl: 'https://x/api/files/quote/a.stl?exp=1&sig=2',
      reviewReason: undefined,
    } as any);
    expect(item().pricing.quoteLineId).toBe('ql-1');
  });

  it('priceInputsChanged only looks at the keys being updated', () => {
    expect(priceInputsChanged({ quantity: 1 } as any, {} as any)).toBe(false);
    expect(priceInputsChanged({ quantity: 1 } as any, { quantity: 2 } as any)).toBe(true);
  });
});
