import { describe, it, expect, vi, beforeEach } from 'vitest';

// Metorite 1559: a part added to a New quote started on materialId 'PLA' (a
// name, not a material id), and the slice /pricing/calculate priced it from
// was thrown away, so the part kept its pre-slice estimate and was saved with
// no layers, print time or filament.

vi.mock('@/lib/api', () => ({ calculatePrice: vi.fn() }));

import { calculatePrice } from '@/lib/api';
import { queryClient } from '@/lib/queryClient';
import { QUERY_KEYS } from '@/hooks/useReferenceData';
import { useInternalQuoteStore } from '../internalQuoteStore';

const file = (id: string) => ({
  id, name: `${id}.stl`, size: 1, type: '.stl', url: `https://x/api/files/quote/${id}.stl`, uploadedAt: new Date(),
  geometryHash: '', volumeMm3: 0, surfaceAreaMm2: 0, boundingBox: [10, 10, 10] as [number, number, number],
  triangleCount: 0, isManifold: true, analysisStatus: 'ready' as const,
});
const slice = {
  printTimeSeconds: 3600, filamentGrams: 53.8, filamentMeters: 18, massGrams: 53.8, layers: 174,
  supportVolumeMm3: 0, infillVolumeMm3: 1000, shellVolumeMm3: 2000,
};
const priced = (extra: Record<string, unknown> = {}) => ({
  quoteLineId: 'q1', unit_price: 120, total_price: 120, material_cost: 50, machineTime_price: 40,
  support_cost: 0, post_processing_cost: 0, margin_price: 30, marginPercent: 25, shipping_price: 40,
  slicer: slice, ...extra,
});
const MATERIALS = [
  { id: 'mat-ultem', name: 'ULTEM-1010', pricePerGram: 220, colors: [] },
  { id: 'mat-pla', name: 'PLA', pricePerGram: 8, colors: [] },
  { id: 'mat-petg', name: 'PETG', pricePerGram: 9, colors: [] },
];

beforeEach(() => {
  vi.mocked(calculatePrice).mockReset().mockResolvedValue(priced() as any);
  queryClient.setQueryData(QUERY_KEYS.materials, MATERIALS);
  useInternalQuoteStore.setState({ currentInternalQuote: null } as any);
  useInternalQuoteStore.getState().createQuote();
});

const item = (id: string) => useInternalQuoteStore.getState().currentInternalQuote!.items.find((i) => i.id === id)!;

describe('internalQuoteStore: a new part (Metorite 1559)', () => {
  it("starts on the default material's real id, and is priced with it", async () => {
    useInternalQuoteStore.getState().addItemsToQuote([file('a'), file('b')]);
    expect(item('a').config.materialId).toBe('mat-pla');
    expect(item('b').config.materialId).toBe('mat-pla');
    await vi.waitFor(() => expect(calculatePrice).toHaveBeenCalledTimes(2));
    expect(vi.mocked(calculatePrice).mock.calls[0][0].config.materialId).toBe('mat-pla');
  });

  // Staff see inactive materials too. An inactive or non-FDM default made
  // every new part's automatic price fail with a 400.
  it('starts on the cheapest active FDM material, never an inactive or non-FDM one', () => {
    queryClient.setQueryData(QUERY_KEYS.materials, [
      { id: 'mat-old', name: 'Old PLA', pricePerGram: 2, colors: [], family: 'fdm', isActive: false },
      { id: 'mat-resin', name: 'Grey resin', pricePerGram: 3, colors: [], family: 'sla', isActive: true },
      { id: 'mat-petg', name: 'PETG', pricePerGram: 9, colors: [], family: 'fdm', isActive: true },
      { id: 'mat-pla', name: 'PLA', pricePerGram: 8, colors: [], family: 'fdm' },
    ]);
    useInternalQuoteStore.getState().addItemsToQuote([file('a')], { price: false });
    expect(item('a').config.materialId).toBe('mat-pla');
  });

  it('keeps the slice its price was made from, not the pre-slice estimate', async () => {
    useInternalQuoteStore.getState().addItemsToQuote([file('a')]);
    expect(item('a').slicerOutput?.estimate).toBe(true);
    await vi.waitFor(() => expect(item('a').pricing.calculatedPrice).toBe(120));
    expect(item('a').slicerOutput?.estimate).toBeFalsy();
    expect(item('a').slicerOutput).toMatchObject({ layers: 174, printTimeSeconds: 3600, filamentGrams: 53.8 });
  });

  it('keeps the current slice when the price comes back without one', async () => {
    vi.mocked(calculatePrice).mockResolvedValue(priced({ slicer: {} }) as any);
    useInternalQuoteStore.getState().addItemsToQuote([file('a')], { price: false });
    useInternalQuoteStore.getState().setItemAnalysis('a', { ...slice, layers: 99 } as any, item('a').pricing);
    await useInternalQuoteStore.getState().calculateItemPricing('a');
    expect(item('a').pricing.calculatedPrice).toBe(120);
    expect(item('a').slicerOutput).toMatchObject({ layers: 99 });
  });
});
