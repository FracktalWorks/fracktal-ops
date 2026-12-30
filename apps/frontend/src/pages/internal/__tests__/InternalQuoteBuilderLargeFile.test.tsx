import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, act, fireEvent } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

// Direct uploads (Metorite 1569) in the staff quote builder: a part over the
// single-request size isn't downloaded and sliced by Analyse (that would
// 413); it's priced once by the server from its stored copy, or, at the
// auto-price limit and over (Metorite 1588), the server says our team
// prices it (LARGE_FILE_MESSAGE).

const { mockGetUploadConfig } = vi.hoisted(() => ({ mockGetUploadConfig: vi.fn() }));
vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/api')>()),
  calculatePrice: vi.fn(),
  uploadFiles: vi.fn(),
  analyzeFile: vi.fn(),
  getUploadConfig: () => mockGetUploadConfig(),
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
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => <div data-testid="thumbnail" /> }));

import { calculatePrice, uploadFiles, analyzeFile } from '@/lib/api';
import { DIRECT_UPLOAD_DISABLED, LARGE_FILE_MESSAGE } from '@/lib/uploadLimits';
import { useInternalQuoteStore } from '@/store/internalQuoteStore';
import InternalQuoteBuilder from '../InternalQuoteBuilder';

const FLAG_ON = { directUploadEnabled: true, maxDirectUploadBytes: 300e6, forwardMaxBytes: 30e6, autoPriceMaxBytes: 50e6, chunkSizeBytes: 8 * 1024 * 1024 };

function sizedFile(name: string, size: number): File {
  const f = new File(['solid x'], name);
  Object.defineProperty(f, 'size', { value: size });
  return f;
}

function renderBuilder(entry = '/dashboard/quote/new') {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[entry]}>
        <Routes>
          <Route path="/dashboard/quote/new" element={<InternalQuoteBuilder />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function drop(container: HTMLElement, file: File) {
  await act(async () => {
    fireEvent.change(container.querySelector('input[type="file"]')!, { target: { files: [file] } });
  });
}

beforeEach(() => {
  toastMock.mockReset();
  mockGetUploadConfig.mockReset().mockResolvedValue(DIRECT_UPLOAD_DISABLED);
  vi.mocked(calculatePrice).mockReset().mockRejectedValue({
    response: { status: 422, data: { detail: { code: 'LARGE_FILE', message: LARGE_FILE_MESSAGE } } },
  });
  vi.mocked(uploadFiles).mockReset().mockImplementation(async (files: File[]) => ({
    message: 'ok',
    files: files.map((f) => ({ original_name: f.name, stored_name: 'x', url: 'https://x/api/files/quote/x.stl', size: f.size, analysis: null })),
  }) as any);
  vi.mocked(analyzeFile).mockReset().mockResolvedValue({
    geometry: { volumeMm3: 5000, surfaceAreaMm2: 900, boundingBox: [20, 20, 20], triangleCount: 12, isManifold: true, geometryHash: 'h' },
    slicer: { printTimeSeconds: 5400, filamentGrams: 61.2, filamentMeters: 20, massGrams: 61.2, layers: 212, supportVolumeMm3: 0, infillVolumeMm3: 1000, shellVolumeMm3: 2000 },
  } as any);
  window.fetch = vi.fn(async () => ({ ok: true, json: async () => ({}), blob: async () => new Blob(['solid x']) })) as any;
  useInternalQuoteStore.setState({ currentInternalQuote: null });
});

describe('quote builder: large files', () => {
  it('flag on: a 200 MB part is uploaded with progress, priced once, never analysed', async () => {
    mockGetUploadConfig.mockResolvedValue(FLAG_ON);
    useInternalQuoteStore.getState().createQuote();
    const { container } = renderBuilder();
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });

    await drop(container, sizedFile('housing.stl', 200_000_000));

    await waitFor(() => expect(calculatePrice).toHaveBeenCalledTimes(1));
    expect(analyzeFile).not.toHaveBeenCalled();
    const options = vi.mocked(uploadFiles).mock.calls[0][2]!;
    expect(options.signal).toBeInstanceOf(AbortSignal);
    await waitFor(() =>
      expect(useInternalQuoteStore.getState().currentInternalQuote!.items[0].pricingError).toBe(LARGE_FILE_MESSAGE),
    );
  });

  it('flag on: a 40 MB part is priced from its stored copy, never downloaded for Analyse', async () => {
    mockGetUploadConfig.mockResolvedValue(FLAG_ON);
    vi.mocked(calculatePrice).mockReset().mockResolvedValue({
      quoteLineId: 'q1', unit_price: 120, total_price: 120, charges: [], fitReport: [], dfmVerdict: 'pass',
      slicer: { printTimeSeconds: 3600, filamentGrams: 40, filamentMeters: 13, layers: 200, massGrams: 40 },
      geometry: { volumeMm3: 30000, boundingBox: [50, 50, 50], triangleCount: 900000, isManifold: true },
    } as any);
    useInternalQuoteStore.getState().createQuote();
    const { container } = renderBuilder();
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });

    await drop(container, sizedFile('bracket.stl', 40_000_000));

    await waitFor(() => expect(calculatePrice).toHaveBeenCalledTimes(1));
    expect(analyzeFile).not.toHaveBeenCalled();
    expect(window.fetch).not.toHaveBeenCalled();
  });

  it('flag on: 300,000,001 bytes is refused before any upload', async () => {
    mockGetUploadConfig.mockResolvedValue(FLAG_ON);
    useInternalQuoteStore.getState().createQuote();
    const { container } = renderBuilder();
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });

    await drop(container, sizedFile('huge.stl', 300_000_001));
    expect(uploadFiles).not.toHaveBeenCalled();
    expect(toastMock.mock.calls[0][0].description).toContain('huge.stl: over the 300 MB upload limit');
  });

  it('flag off: the 30 MB cap, and a 20 MB part is analysed as before', async () => {
    useInternalQuoteStore.getState().createQuote();
    const { container } = renderBuilder();
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });

    await drop(container, sizedFile('big.stl', 31_000_000));
    expect(uploadFiles).not.toHaveBeenCalled();
    expect(toastMock.mock.calls[0][0].description).toContain('big.stl: over the 30 MB upload limit');

    await drop(container, sizedFile('part.stl', 20_000_000));
    await waitFor(() => expect(analyzeFile).toHaveBeenCalledTimes(1));
  });

  it('shows the upload progress bar while uploading', async () => {
    mockGetUploadConfig.mockResolvedValue(FLAG_ON);
    let report: (p: { percent: number; loaded: number; total: number }) => void = () => {};
    vi.mocked(uploadFiles).mockImplementation((_f: File[], _l: unknown, opts: any) => new Promise(() => { report = opts.onProgress; }));
    useInternalQuoteStore.getState().createQuote();
    const { container } = renderBuilder();
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });

    await drop(container, sizedFile('housing.stl', 200_000_000));
    await act(async () => { report({ percent: 42, loaded: 84e6, total: 200e6 }); });
    expect(screen.getByText('42%')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /cancel/i })).toBeInTheDocument();
  });

  // Security review P1: an order-loaded part has no File in the browser; it
  // was mapped with size 0, so its 300 MB file was previewed (downloaded and
  // parsed). The server's stored size now reaches the card.
  it('an order-loaded part with a large stored size shows no preview and is never downloaded', async () => {
    mockGetUploadConfig.mockResolvedValue(FLAG_ON);
    const fileUrl = 'https://x/api/files/quote/' + 'ab'.repeat(32) + '.stl';
    const fetchMock = vi.fn(async (url: any) => {
      if (String(url).includes('/api/customers/orders/o1')) {
        return { ok: true, json: async () => ({
          id: 'o1', items: [{ id: 'it1', fileName: 'housing.stl', folderPath: fileUrl, fileSizeBytes: 250_000_000, quantity: 1 }],
        }) };
      }
      return { ok: true, json: async () => ({}), blob: async () => new Blob(['solid x']) };
    });
    window.fetch = fetchMock as any;
    renderBuilder('/dashboard/quote/new?orderId=o1');

    await waitFor(() => expect(useInternalQuoteStore.getState().currentInternalQuote?.items[0]?.file.size).toBe(250_000_000));
    await waitFor(() => expect(screen.getByTestId('large-file-note')).toBeInTheDocument());
    expect(screen.queryByTestId('thumbnail')).not.toBeInTheDocument();
    await waitFor(() => expect(calculatePrice).toHaveBeenCalled());
    expect(analyzeFile).not.toHaveBeenCalled();
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/api/files/'))).toBe(false);
  });
});
