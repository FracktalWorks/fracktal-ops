import { describe, it, expect, vi, beforeEach } from 'vitest';

vi.mock('@/lib/api', () => ({
  calculatePrice: vi.fn(),
}));

import { calculatePrice } from '@/lib/api';
import { useInternalQuoteStore, isPriceStale } from '../internalQuoteStore';
import type { AnalyzedFile } from '@/types/customer';
import type { InternalPricing, SlicerOutput } from '@/types/internal';

const file: AnalyzedFile = {
  id: 'f1', name: 'bracket.stl', size: 1024, type: '.stl',
  url: 'https://example.com/api/files/quote/bracket.stl', uploadedAt: new Date(),
  geometryHash: 'hash-1', volumeMm3: 15000, surfaceAreaMm2: 5000, boundingBox: [20, 20, 20],
  triangleCount: 1000, isManifold: true, analysisStatus: 'ready',
};

// A real slice (not an estimate), so the stale check applies.
const slice = {
  estimate: false, printTimeSeconds: 3600, filamentGrams: 20, filamentMeters: 6.7,
  filamentVolumeMm3: 16000, massGrams: 20, layers: 100,
  supportVolumeMm3: 0, infillVolumeMm3: 8000, shellVolumeMm3: 8000,
} as SlicerOutput;

const pricing: InternalPricing = {
  calculatedPrice: 500, finalPrice: 500,
  breakdown: { material_cost: 200, machineTime_price: 150, support_cost: 50, post_processing_cost: 25 },
  margin_price: 75, marginPercent: 15,
};

const item = () => useInternalQuoteStore.getState().currentInternalQuote!.items[0];

describe('Cannot Print and out-of-date prices (#486)', () => {
  beforeEach(() => {
    vi.mocked(calculatePrice).mockReset();
    useInternalQuoteStore.getState().createQuote();
    useInternalQuoteStore.getState().addItemsToQuote([file], { price: false });
    // Priced from a real slice at the current settings.
    useInternalQuoteStore.getState().setItemAnalysis(item().id, slice, pricing);
  });

  it('flags the restored price as out of date when settings changed while Cannot Print was on', () => {
    expect(isPriceStale(item())).toBe(false);

    useInternalQuoteStore.getState().setCannotPrint(item().id, true, 'Wall too thin');
    useInternalQuoteStore.getState().updateItemConfig(item().id, { quantity: 5 });
    // A Cannot Print part is never "out of date": it isn't priced.
    expect(isPriceStale(item())).toBe(false);

    useInternalQuoteStore.getState().setCannotPrint(item().id, false);
    expect(item().pricing).toEqual(pricing);
    expect(isPriceStale(item())).toBe(true);
  });

  it('does not flag the restored price when nothing changed', () => {
    useInternalQuoteStore.getState().setCannotPrint(item().id, true, 'Wall too thin');
    useInternalQuoteStore.getState().setCannotPrint(item().id, false);
    expect(isPriceStale(item())).toBe(false);
  });

  it('keeps a part at ₹0 when its slice result arrives after Cannot Print, and restores that new price', async () => {
    let resolve!: (v: unknown) => void;
    vi.mocked(calculatePrice).mockReturnValue(new Promise((r) => { resolve = r; }) as any);

    const pending = useInternalQuoteStore.getState().updateItemSlicerOutput(item().id, slice);
    useInternalQuoteStore.getState().setCannotPrint(item().id, true, 'Wall too thin');
    resolve({ unit_price: 900, total_price: 900, breakdown: {}, quoteLineId: 'q1' });
    await pending;

    expect(item().cannotPrint).toBe(true);
    expect(item().pricing.calculatedPrice).toBe(0);
    expect(item().pricing.finalPrice).toBe(0);
    expect(useInternalQuoteStore.getState().currentInternalQuote!.subtotal).toBe(0);

    useInternalQuoteStore.getState().setCannotPrint(item().id, false);
    expect(item().pricing.calculatedPrice).toBeGreaterThan(0);
    expect(item().pricing.calculatedPrice).not.toBe(pricing.calculatedPrice);
    expect(isPriceStale(item())).toBe(false);
  });
});
