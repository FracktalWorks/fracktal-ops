import { describe, it, expect, beforeEach } from 'vitest';
import { useInternalQuoteStore } from '../internalQuoteStore';
import type { AnalyzedFile } from '@/types/customer';

const makeFile = (id = 'f1', name = 'bracket.stl'): AnalyzedFile => ({
  id,
  name,
  size: 1024,
  type: '.stl',
  url: `https://example.com/api/files/quote/${name}`,
  uploadedAt: new Date(),
  geometryHash: 'hash-1',
  volumeMm3: 15000,
  surfaceAreaMm2: 5000,
  boundingBox: [20, 20, 20],
  triangleCount: 1000,
  isManifold: true,
  analysisStatus: 'ready',
});

describe('internalQuoteStore setCannotPrint (#486)', () => {
  beforeEach(() => {
    useInternalQuoteStore.getState().createQuote();
    useInternalQuoteStore.getState().addItemsToQuote([makeFile()], { price: false });
  });

  it('restores original calculated price, breakdown, and quote totals when Cannot Print is toggled off', () => {
    const store = useInternalQuoteStore.getState();
    const item = store.currentInternalQuote!.items[0];
    const originalPricing = {
      calculatedPrice: 500,
      finalPrice: 500,
      breakdown: {
        material_cost: 200,
        machineTime_price: 150,
        support_cost: 50,
        post_processing_cost: 25,
      },
      margin_price: 75,
      marginPercent: 15,
    };

    store.updateItemPricing(item.id, originalPricing);
    expect(useInternalQuoteStore.getState().currentInternalQuote!.items[0].pricing.calculatedPrice).toBe(500);
    expect(useInternalQuoteStore.getState().currentInternalQuote!.subtotal).toBe(500);

    // Toggle Cannot Print ON -> zeros item price and excludes from subtotal
    useInternalQuoteStore.getState().setCannotPrint(item.id, true, 'Wall too thin');
    const unprintable = useInternalQuoteStore.getState().currentInternalQuote!.items[0];
    expect(unprintable.cannotPrint).toBe(true);
    expect(unprintable.pricing.calculatedPrice).toBe(0);
    expect(unprintable.pricing.finalPrice).toBe(0);
    expect(useInternalQuoteStore.getState().currentInternalQuote!.subtotal).toBe(0);

    // Toggle Cannot Print OFF -> restores original pricing and subtotal
    useInternalQuoteStore.getState().setCannotPrint(item.id, false);
    const restored = useInternalQuoteStore.getState().currentInternalQuote!.items[0];
    expect(restored.cannotPrint).toBe(false);
    expect(restored.cannotPrintReason).toBeUndefined();
    expect(restored.pricing).toEqual(originalPricing);
    expect(useInternalQuoteStore.getState().currentInternalQuote!.subtotal).toBe(500);
  });

  it('restores manual overridePrice and does not lose it on repeated setCannotPrint(true) calls', () => {
    const store = useInternalQuoteStore.getState();
    const item = store.currentInternalQuote!.items[0];

    store.overrideItemPrice(item.id, 750);
    expect(useInternalQuoteStore.getState().currentInternalQuote!.items[0].pricing.overridePrice).toBe(750);

    // Calling setCannotPrint(true) twice (e.g. updating reason) must keep original previousPricing
    useInternalQuoteStore.getState().setCannotPrint(item.id, true, 'Initial reason');
    useInternalQuoteStore.getState().setCannotPrint(item.id, true, 'Updated reason');

    useInternalQuoteStore.getState().setCannotPrint(item.id, false);
    const restored = useInternalQuoteStore.getState().currentInternalQuote!.items[0];
    expect(restored.pricing.calculatedPrice).toBe(750);
    expect(restored.pricing.overridePrice).toBe(750);
    expect(useInternalQuoteStore.getState().currentInternalQuote!.subtotal).toBe(750);
  });
});

