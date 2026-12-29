import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, act, fireEvent } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

// Metorite 1559: every part uploaded with New quote showed "Couldn't analyze
// this file: Item not found in the current quote." and was never analysed.
// handleAnalyzeItem read the quote from the render before the part was
// added, so it could not find the part it had just been asked to analyse.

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

import { calculatePrice, uploadFiles, analyzeFile } from '@/lib/api';
import { useInternalQuoteStore, isPriceStale } from '@/store/internalQuoteStore';
import InternalQuoteBuilder from '../InternalQuoteBuilder';

const slice = {
  printTimeSeconds: 5400, filamentGrams: 61.2, filamentMeters: 20, massGrams: 61.2, layers: 212,
  supportVolumeMm3: 0, infillVolumeMm3: 1000, shellVolumeMm3: 2000,
};

beforeEach(() => {
  toastMock.mockReset();
  vi.mocked(calculatePrice).mockReset().mockResolvedValue({
    quoteLineId: 'q1', unit_price: 480, total_price: 480, material_cost: 200, machineTime_price: 180,
    support_cost: 0, post_processing_cost: 0, margin_price: 100, marginPercent: 25, shipping_price: 40,
    slicer: slice,
  } as any);
  vi.mocked(uploadFiles).mockReset().mockResolvedValue({
    message: 'ok',
    files: [{ original_name: 'gear.stl', stored_name: 'x', url: 'https://x/api/files/quote/x.stl', size: 1, analysis: null }],
  } as any);
  vi.mocked(analyzeFile).mockReset().mockResolvedValue({
    geometry: { volumeMm3: 5000, surfaceAreaMm2: 900, boundingBox: [20, 20, 20], triangleCount: 12, isManifold: true, geometryHash: 'h' },
    slicer: slice,
  } as any);
  // The model file the builder downloads before analysing it.
  window.fetch = vi.fn(async () => ({ ok: true, json: async () => ({}), blob: async () => new Blob(['solid x']) })) as any;
  useInternalQuoteStore.setState({ currentInternalQuote: null });
});

describe('quote builder: uploading a part (Metorite 1559)', () => {
  it('analyses the uploaded part, with no error', async () => {
    useInternalQuoteStore.getState().createQuote();
    const { container } = render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={['/dashboard/quote/new']}>
          <Routes>
            <Route path="/dashboard/quote/new" element={<InternalQuoteBuilder />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    await act(async () => {
      fireEvent.change(input, { target: { files: [new File(['solid x'], 'gear.stl')] } });
    });

    await waitFor(() => expect(analyzeFile).toHaveBeenCalledTimes(1));
    expect(vi.mocked(analyzeFile).mock.calls[0][0].file.name).toBe('gear.stl');
    expect(toastMock).not.toHaveBeenCalledWith(expect.objectContaining({ variant: 'destructive' }));
  });

  // /analyze slices on analyzeFile's default printer; the price comes from
  // the machine the server picks. The part must keep, and save, the slice its
  // price came from, priced once (an upload used to cost two /calculate calls).
  it('prices an uploaded part once, and keeps and saves the slice its price came from', async () => {
    vi.mocked(analyzeFile).mockResolvedValue({
      geometry: { volumeMm3: 5000, surfaceAreaMm2: 900, boundingBox: [20, 20, 20], triangleCount: 12, isManifold: true, geometryHash: 'h' },
      slicer: { ...slice, layers: 100, printTimeSeconds: 1000, filamentGrams: 10 },
    } as any);
    vi.mocked(calculatePrice).mockResolvedValue({
      quoteLineId: 'q1', unit_price: 480, total_price: 480, material_cost: 200, machineTime_price: 180,
      support_cost: 0, post_processing_cost: 0, margin_price: 100, marginPercent: 25, shipping_price: 40,
      slicer: { ...slice, layers: 212, printTimeSeconds: 5400, filamentGrams: 61.2 },
    } as any);
    const posts: any[] = [];
    window.fetch = vi.fn(async (url: any, init: any) => {
      if (String(url).endsWith('/api/quotes/') && init?.method === 'POST') posts.push(JSON.parse(init.body));
      return { ok: true, json: async () => ({ items: [] }), blob: async () => new Blob(['solid x']) };
    }) as any;
    useInternalQuoteStore.getState().createQuote();
    const { container } = renderBuilder();

    await act(async () => {
      fireEvent.change(container.querySelector('input[type="file"]')!, { target: { files: [new File(['solid x'], 'gear.stl')] } });
    });
    await waitFor(() => expect(useInternalQuoteStore.getState().currentInternalQuote!.items[0]?.pricing.calculatedPrice).toBe(480));
    // Let any second pricing call land before counting.
    await act(async () => { await new Promise((r) => setTimeout(r, 50)); });

    expect(calculatePrice).toHaveBeenCalledTimes(1);
    expect(useInternalQuoteStore.getState().currentInternalQuote!.items[0].slicerOutput).toMatchObject({ layers: 212, printTimeSeconds: 5400 });

    await act(async () => { fireEvent.click(screen.getAllByRole('button', { name: /save as draft|save draft/i })[0]); });
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].items[0]).toMatchObject({ layers: 212, printTimeSeconds: 5400, filamentGrams: 61.2 });
  });

  it('prices an uploaded part once on its own when Analyse fails', async () => {
    vi.mocked(analyzeFile).mockRejectedValue(new Error('slicer down'));
    useInternalQuoteStore.getState().createQuote();
    const { container } = renderBuilder();

    await act(async () => {
      fireEvent.change(container.querySelector('input[type="file"]')!, { target: { files: [new File(['solid x'], 'gear.stl')] } });
    });
    await waitFor(() => expect(useInternalQuoteStore.getState().currentInternalQuote!.items[0]?.pricing.calculatedPrice).toBe(480));
    await act(async () => { await new Promise((r) => setTimeout(r, 50)); });
    expect(calculatePrice).toHaveBeenCalledTimes(1);
  });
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

const upload = async (container: HTMLElement, names: string[]) => {
  await act(async () => {
    fireEvent.change(container.querySelector('input[type="file"]')!, {
      target: { files: names.map((n) => new File(['solid x'], n)) },
    });
  });
};

describe('quote builder: Analyse priced but the price failed (Metorite 1559)', () => {
  it('keeps the reason, and prices the part once', async () => {
    vi.mocked(calculatePrice).mockRejectedValue({
      response: { status: 422, data: { detail: 'This part takes too long to slice automatically, so it needs a manual review.' } },
    });
    useInternalQuoteStore.getState().createQuote();
    const { container } = renderBuilder();
    await upload(container, ['gear.stl']);

    await waitFor(() => expect(useInternalQuoteStore.getState().currentInternalQuote!.items[0]?.pricingError).toMatch(/too long to slice/));
    await act(async () => { await new Promise((r) => setTimeout(r, 50)); });
    expect(analyzeFile).toHaveBeenCalledTimes(1);
    expect(calculatePrice).toHaveBeenCalledTimes(1);
  });

  // The part keeps its old price, so it must keep the settings that price was
  // made with: stamping the new ones made it look up to date and unblocked Send.
  it('leaves a changed part out of date, with Send blocked, when its new price fails', async () => {
    const store = useInternalQuoteStore.getState();
    store.createQuote({ existingCustomerId: '', name: 'Asha', email: 'asha@example.com' } as any);
    store.addItemsToQuote([{
      id: 'p1', name: 'gear.stl', size: 1, type: '.stl', url: 'https://x/api/files/quote/p1.stl', uploadedAt: new Date(),
      geometryHash: '', volumeMm3: 5000, surfaceAreaMm2: 0, boundingBox: [10, 10, 10], triangleCount: 0, isManifold: true,
      analysisStatus: 'ready',
    }], { price: false });
    store.setItemAnalysis('p1', slice as any, {
      calculatedPrice: 300, finalPrice: 300, margin_price: 0, marginPercent: 0,
      breakdown: { material_cost: 1, machineTime_price: 1, support_cost: 0, post_processing_cost: 0 },
    });
    store.updateItemConfig('p1', { infillPercent: 60 });
    vi.mocked(calculatePrice).mockRejectedValue(new Error('slicer down'));

    // Analyse succeeded (its slice), the price did not.
    await act(async () => { await useInternalQuoteStore.getState().updateItemSlicerOutput('p1', { ...slice, layers: 300 } as any); });

    const part = useInternalQuoteStore.getState().currentInternalQuote!.items[0];
    expect(part.pricing.calculatedPrice).toBe(300);
    expect(part.pricingError).toBeTruthy();
    renderBuilder();
    expect(screen.getByRole('button', { name: /save & send to customer/i })).toBeDisabled();
    expect(isPriceStale(part)).toBe(true);
  });
});

describe('quote builder: several files in one upload (Metorite 1559)', () => {
  it('prices each part exactly once', async () => {
    vi.mocked(uploadFiles).mockResolvedValue({
      message: 'ok',
      files: ['a', 'b', 'c'].map((n) => ({ original_name: `${n}.stl`, stored_name: n, url: `https://x/api/files/quote/${n}.stl`, size: 1, analysis: null })),
    } as any);
    useInternalQuoteStore.getState().createQuote();
    const { container } = renderBuilder();
    await upload(container, ['a.stl', 'b.stl', 'c.stl']);

    await waitFor(() => expect(useInternalQuoteStore.getState().currentInternalQuote!.items.every((i) => i.pricing.calculatedPrice === 480)).toBe(true));
    await act(async () => { await new Promise((r) => setTimeout(r, 50)); });
    expect(analyzeFile).toHaveBeenCalledTimes(3);
    const priced = vi.mocked(calculatePrice).mock.calls.map((c) => c[0].uploadedFileId).sort();
    expect(priced).toEqual(['https://x/api/files/quote/a.stl', 'https://x/api/files/quote/b.stl', 'https://x/api/files/quote/c.stl']);
  });
});
