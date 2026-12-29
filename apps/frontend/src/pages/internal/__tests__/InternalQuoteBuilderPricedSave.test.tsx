import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

// Metorite 1559: a part added with New quote and priced automatically was
// saved with no material (the name 'PLA', which the server never linked) and
// no layers or print time (the price's own slice was dropped for the
// pre-slice estimate, and only a real slice is saved).

vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/api')>()),
  calculatePrice: vi.fn(),
  uploadFiles: vi.fn(),
  analyzeFile: vi.fn(),
  searchCustomers: vi.fn().mockResolvedValue({ customers: [], total: 0 }),
  getAuthHeaders: () => ({ Authorization: 'Bearer t' }),
}));
vi.mock('@/hooks/useReferenceData', () => ({
  useMachinesQuery: () => ({ data: [] }),
  useProcessesQuery: () => ({ data: [] }),
  useMaterialsQuery: () => ({ data: [] }),
  useInfillOptionsQuery: () => ({ data: [] }),
  usePrecisionOptionsQuery: () => ({ data: [] }),
  QUERY_KEYS: { materials: ['materials'], precisionOptions: ['precision'] },
}));
vi.mock('@/hooks/useInternalData', () => ({
  useInvalidateInternalData: () => ({
    invalidateQuotes: vi.fn().mockResolvedValue(undefined),
    invalidateOrders: vi.fn().mockResolvedValue(undefined),
    invalidateOrder: vi.fn().mockResolvedValue(undefined),
  }),
}));
const { toastMock } = vi.hoisted(() => ({ toastMock: vi.fn() }));
vi.mock('@/hooks/use-toast', () => ({ toast: toastMock }));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));

import { calculatePrice } from '@/lib/api';
import { queryClient as appQueryClient } from '@/lib/queryClient';
import { useInternalQuoteStore } from '@/store/internalQuoteStore';
import InternalQuoteBuilder from '../InternalQuoteBuilder';

const file = (id: string, name: string) => ({
  id, name, size: 1, type: '.stl', url: `https://x/api/files/quote/${id}.stl`, uploadedAt: new Date(),
  geometryHash: '', volumeMm3: 0, surfaceAreaMm2: 0, boundingBox: [10, 10, 10] as [number, number, number],
  triangleCount: 0, isManifold: true, analysisStatus: 'ready' as const,
});
const slice = {
  printTimeSeconds: 5400.6, filamentGrams: 61.2, filamentMeters: 20, massGrams: 61.2, layers: 212,
  supportVolumeMm3: 0, infillVolumeMm3: 1000, shellVolumeMm3: 2000,
};
const priceResponse = (unit: number, slicer: unknown) => ({
  quoteLineId: 'q1', unit_price: unit, total_price: unit, material_cost: 200, machineTime_price: 180,
  support_cost: 0, post_processing_cost: 0, margin_price: 100, marginPercent: 25, shipping_price: 40,
  slicer,
});

beforeEach(() => {
  vi.mocked(calculatePrice).mockReset().mockResolvedValue(priceResponse(480, slice) as any);
  toastMock.mockReset();
  appQueryClient.setQueryData(['materials'], [
    { id: 'mat-abs', name: 'ABS', pricePerGram: 10, colors: [] },
    { id: 'mat-pla', name: 'PLA', pricePerGram: 8, colors: [] },
  ]);
  useInternalQuoteStore.setState({ currentInternalQuote: null });
});

function renderBuilder() {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={['/dashboard/quote/new']}>
        <Routes>
          <Route path="/dashboard/quote/new" element={<InternalQuoteBuilder />} />
          <Route path="/dashboard/quotes" element={<p>quotes list</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

// Records each POST /api/quotes/ body; any other fetch (the model file the
// builder downloads to analyse) answers OK.
function capturePosts() {
  const posts: any[] = [];
  window.fetch = vi.fn(async (url: any, init: any) => {
    if (String(url).endsWith('/api/quotes/') && init?.method === 'POST') posts.push(JSON.parse(init.body));
    return { ok: true, json: async () => ({ items: [] }), blob: async () => new Blob(['solid x']) };
  }) as any;
  return posts;
}

const saveDraft = async () => {
  await act(async () => { fireEvent.click(screen.getAllByRole('button', { name: /save as draft|save draft/i })[0]); });
};

describe('quote builder: a part priced automatically (Metorite 1559)', () => {
  it('is saved with its material id, layers, print time and filament', async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file('p1', 'gear.stl')]);
    await waitFor(() => expect(useInternalQuoteStore.getState().currentInternalQuote!.items[0].pricing.calculatedPrice).toBe(480));

    const posts = capturePosts();
    renderBuilder();
    await saveDraft();

    await waitFor(() => expect(posts).toHaveLength(1));
    const [saved] = posts[0].items;
    expect(saved).toMatchObject({ materialId: 'mat-pla', layers: 212, printTimeSeconds: 5401, filamentGrams: 61.2 });
  });

  it('a part re-priced by Calculate is saved with the new slice, not the earlier one', async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote();
    store.addItemsToQuote([file('p1', 'gear.stl')], { price: false });
    store.setItemAnalysis('p1', { ...slice, layers: 100, printTimeSeconds: 1800, filamentGrams: 20 } as any, {
      calculatedPrice: 300, finalPrice: 300, margin_price: 0, marginPercent: 0,
      breakdown: { material_cost: 1, machineTime_price: 1, support_cost: 0, post_processing_cost: 0 },
    });
    act(() => { useInternalQuoteStore.getState().updateItemConfig('p1', { infillPercent: 60 }); });
    vi.mocked(calculatePrice).mockResolvedValue(priceResponse(520, { ...slice, layers: 250, printTimeSeconds: 7200.4, filamentGrams: 88.5 }) as any);

    const posts = capturePosts();
    renderBuilder();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^calculate$/i })); });
    await waitFor(() => expect(useInternalQuoteStore.getState().currentInternalQuote!.items[0].pricing.calculatedPrice).toBe(520));
    await saveDraft();

    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].items[0]).toMatchObject({ layers: 250, printTimeSeconds: 7200, filamentGrams: 88.5 });
  });
});
