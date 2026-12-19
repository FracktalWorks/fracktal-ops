import { describe, it, expect, vi, beforeEach } from 'vitest';

vi.mock('@/lib/api', () => ({
  calculatePrice: vi.fn().mockResolvedValue({
    unit_price: 100, total_price: 100, breakdown: {}, quoteLineId: 'q1',
  }),
}));

import { calculatePrice } from '@/lib/api';
import { useInternalQuoteStore } from '../internalQuoteStore';

const file = {
  id: 'f1', name: 'gear.stl', size: 1, type: '.stl', url: 'https://x/api/files/quote/a.stl', uploadedAt: new Date(),
  geometryHash: '', volumeMm3: 0, surfaceAreaMm2: 0, boundingBox: [1, 1, 1] as [number, number, number],
  triangleCount: 0, isManifold: true, analysisStatus: 'ready' as const,
};

describe('internalQuoteStore: Analyse prices once (#372)', () => {
  beforeEach(() => {
    vi.mocked(calculatePrice).mockClear();
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file]);
    vi.mocked(calculatePrice).mockClear();
  });

  it('updating the analysed geometry does not call /calculate by itself', async () => {
    const itemId = useInternalQuoteStore.getState().currentInternalQuote!.items[0].id;
    useInternalQuoteStore.getState().updateItemFile(itemId, { volumeMm3: 1234, triangleCount: 500 });
    await Promise.resolve();
    expect(calculatePrice).not.toHaveBeenCalled();
    expect(useInternalQuoteStore.getState().currentInternalQuote!.items[0].file.volumeMm3).toBe(1234);
  });
});

describe('internalQuoteStore: a part that could not be priced automatically', () => {
  it('keeps the reason, and staff can set the unit price by hand', async () => {
    // Fails from the start, like a part too complex to slice.
    vi.mocked(calculatePrice).mockRejectedValue({
      response: { data: { detail: 'This part takes too long to slice automatically with these settings, so it needs a manual review.' } },
    });
    useInternalQuoteStore.setState({ currentInternalQuote: null } as any);
    useInternalQuoteStore.getState().createQuote();
    useInternalQuoteStore.getState().addItemsToQuote([file]);
    const itemId = useInternalQuoteStore.getState().currentInternalQuote!.items[0].id;
    useInternalQuoteStore.getState().updateItemConfig(itemId, { quantity: 3 });
    await useInternalQuoteStore.getState().calculateItemPricing(itemId);

    let item = useInternalQuoteStore.getState().currentInternalQuote!.items[0];
    expect(item.pricingError).toMatch(/too long to slice/);
    expect(item.pricing.calculatedPrice).toBe(0);

    useInternalQuoteStore.getState().overrideItemPrice(itemId, 1250.5);
    item = useInternalQuoteStore.getState().currentInternalQuote!.items[0];
    // Unit price is what the quote line saves; the line total follows quantity.
    expect(item.pricing.calculatedPrice).toBe(1250.5);
    expect(item.pricing.finalPrice).toBe(3751.5);
    expect(item.pricingError).toBeUndefined();
    vi.mocked(calculatePrice).mockResolvedValue({ unit_price: 100, total_price: 100, breakdown: {}, quoteLineId: 'q1' } as any);
  });
});

describe('internalQuoteStore: custom lines, discount, and cannot-print totals (#553)', () => {
  it('recalculates subtotal, discount, tax, and total when adding/removing custom lines and changing discount', () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file], { price: false });
    const itemId = useInternalQuoteStore.getState().currentInternalQuote!.items[0].id;
    store.overrideItemPrice(itemId, 1000);

    store.addCustomLineItem({
      description: 'Post-processing',
      category: 'finishing',
      quantity: 2,
      unitPrice: 150,
      totalPrice: 300,
    });
    let q = useInternalQuoteStore.getState().currentInternalQuote!;
    expect(q.subtotal).toBe(1300);
    expect(q.tax).toBe(234);
    expect(q.total).toBe(1534);

    store.setDiscount(10, 'Bulk order');
    q = useInternalQuoteStore.getState().currentInternalQuote!;
    expect(q.discount).toBe(130);
    expect(q.tax).toBe(210.6); // 1170 * 0.18
    expect(q.total).toBe(1380.6);

    store.setDiscount(100, 'Free promo');
    q = useInternalQuoteStore.getState().currentInternalQuote!;
    expect(q.discount).toBe(1300);
    expect(q.tax).toBe(0);
    expect(q.total).toBe(0);

    store.setDiscount(0);
    const customId = q.customLineItems[0].id;
    store.removeCustomLineItem(customId);
    q = useInternalQuoteStore.getState().currentInternalQuote!;
    expect(q.subtotal).toBe(1000);
    expect(q.discount).toBe(0);
    expect(q.tax).toBe(180);
    expect(q.total).toBe(1180);
  });

  it('excludes cannotPrint items from parts subtotal while keeping custom line items', () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    const file2 = { ...file, id: 'f2', name: 'bad.stl' };
    store.addItemsToQuote([file, file2], { price: false });
    const items = useInternalQuoteStore.getState().currentInternalQuote!.items;
    store.overrideItemPrice(items[0].id, 1000);
    store.overrideItemPrice(items[1].id, 500);
    store.setCannotPrint(items[1].id, true, 'Thin walls');

    store.addCustomLineItem({
      description: 'Shipping',
      category: 'shipping',
      quantity: 1,
      unitPrice: 100,
      totalPrice: 100,
    });

    const q = useInternalQuoteStore.getState().currentInternalQuote!;
    expect(q.subtotal).toBe(1100);
    expect(q.tax).toBe(198);
    expect(q.total).toBe(1298);
  });
});
