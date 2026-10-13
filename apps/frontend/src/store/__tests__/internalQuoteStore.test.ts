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
