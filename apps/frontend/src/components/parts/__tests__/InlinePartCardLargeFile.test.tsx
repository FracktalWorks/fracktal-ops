// Large files on the customer part card (direct uploads, Metorite 1569):
// no 3D preview over 50 MB, no DFM or slice for a part at the auto-price
// limit or over (priced by our team, Metorite 1588), a 30-50 MB part priced
// from its stored copy, and the upload's progress bar + Cancel.
import { useState } from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { InlinePartCard } from '../InlinePartCard';
import type { InlinePartCardProps } from '../InlinePartCard';
import { UploadCancelledError } from '@/lib/directUpload';
import { DFM_REPORT_TOO_LARGE_MESSAGE, DIRECT_UPLOAD_DISABLED, LARGE_FILE_MESSAGE } from '@/lib/uploadLimits';

vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('../ModelThumbnail', () => ({ ModelThumbnail: () => <div data-testid="thumbnail" /> }));

const mockUploadFiles = vi.fn();
const mockCalculatePrice = vi.fn();
const mockGetUploadConfig = vi.fn();
vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<any>('@/lib/api');
  return {
    ...actual,
    uploadFiles: (...args: any[]) => mockUploadFiles(...args),
    calculatePrice: (...args: any[]) => mockCalculatePrice(...args),
    getUploadConfig: () => mockGetUploadConfig(),
  };
});
const mockAnalyzeDfm = vi.fn();
vi.mock('@/lib/dfmCheckerApi', () => ({ analyzeDfm: (...args: any[]) => mockAnalyzeDfm(...args) }));

import { useCustomerAuthStore } from '@/store/authStore';

const FLAG_ON = { directUploadEnabled: true, maxDirectUploadBytes: 300e6, forwardMaxBytes: 30e6, autoPriceMaxBytes: 50e6, chunkSizeBytes: 8 * 1024 * 1024 };

function sizedFile(size: number, name = 'housing.stl'): File {
  const f = new File(['stl'], name, { type: 'model/stl' });
  Object.defineProperty(f, 'size', { value: size });
  return f;
}

const fdmMaterial = { id: 'mat-fdm-1', name: 'PLA', pricePerGram: 2, density: 1.24, family: 'FDM' };

function baseProps(overrides: Partial<InlinePartCardProps> = {}): InlinePartCardProps {
  return {
    id: 'part-1',
    name: 'housing.stl',
    status: 'ready',
    boundingBox: [0, 0, 0],
    volumeMm3: 0,
    isManifold: true,
    rawFile: sizedFile(1000),
    materialId: '',
    materialName: '',
    materials: [fdmMaterial],
    color: 'White',
    colors: [],
    infillPercent: 20,
    infillOptions: [],
    precisionId: '2',
    precisionOptionId: 'prec-standard',
    precisionOptions: [],
    quantity: 1,
    processes: [{ id: 'FDM', name: 'FDM', family: 'FDM', enabled: true } as any],
    applicationCategoryId: null,
    subApplicationId: null,
    selectedProcessKey: null,
    onRemove: vi.fn(),
    onConfigChange: vi.fn(),
    onPlaceOrder: vi.fn(),
    onGetHelp: vi.fn(),
    ...overrides,
  } as InlinePartCardProps;
}

function Harness(props: InlinePartCardProps) {
  const [materialId, setMaterialId] = useState(props.materialId);
  return (
    <InlinePartCard
      {...props}
      materialId={materialId}
      onConfigChange={(config, options) => {
        if (config.materialId !== undefined) setMaterialId(config.materialId);
        props.onConfigChange(config, options);
      }}
    />
  );
}

function driveToCalculate(id = 'part-1') {
  fireEvent.click(screen.getByText('FDM'));
  for (let i = 0; i < 5; i++) fireEvent.click(screen.getByText('Next'));
  const calcBtn = document.getElementById(`btn-calculate-${id}`) as HTMLButtonElement;
  fireEvent.click(calcBtn);
}

beforeEach(() => {
  vi.clearAllMocks();
  useCustomerAuthStore.getState().setCredentials('mock-token', { id: 'user-1', name: 'Test', email: 't@example.com' });
  mockGetUploadConfig.mockResolvedValue(DIRECT_UPLOAD_DISABLED);
  mockUploadFiles.mockResolvedValue({ files: [{ url: 'https://files.example.com/api/files/quote/x.stl' }] });
  mockAnalyzeDfm.mockResolvedValue({ score: 90, checks: [], auto_orient: null, recommendations: [] });
  mockCalculatePrice.mockResolvedValue({ quoteLineId: 'q1', unit_price: 1, total_price: 1, charges: [], fitReport: [], slicer: {}, geometry: {} });
});

describe('large-file preview', () => {
  it('a file over 50 MB shows its name, size and the note instead of the 3D preview', async () => {
    render(<InlinePartCard {...baseProps({ rawFile: sizedFile(60_000_000) })} />);
    expect(screen.getByText('Large file: preview not shown')).toBeInTheDocument();
    expect(screen.getByText('housing.stl')).toBeInTheDocument();
    expect(screen.getByText(/60 MB/)).toBeInTheDocument();
    expect(screen.queryByTestId('thumbnail')).not.toBeInTheDocument();
  });

  it('a reloaded part (no file in memory) uses its stored size', () => {
    render(<InlinePartCard {...baseProps({ rawFile: undefined, fileSizeBytes: 120_000_000, thumbnailUrl: 'https://x/api/files/quote/a.stl' })} />);
    expect(screen.getByText('Large file: preview not shown')).toBeInTheDocument();
  });

  // Re-review P2: the preview limit is a browser-rendering limit (50 MB),
  // not the 30 MB upload limit: a ~40 MB part, stored before #696 or sent
  // directly, still previews as on main; ~60 MB does not.
  it('a 40 MB part (in memory or by stored size) still previews; 60 MB does not', async () => {
    mockGetUploadConfig.mockResolvedValue(FLAG_ON);
    const stored = 'https://x/api/files/quote/' + 'cd'.repeat(32) + '.stl';
    const { unmount } = render(<InlinePartCard {...baseProps({ rawFile: sizedFile(40_000_000) })} />);
    expect(screen.getByTestId('thumbnail')).toBeInTheDocument();
    unmount();
    const second = render(<InlinePartCard {...baseProps({ rawFile: undefined, fileSizeBytes: 40_000_000, thumbnailUrl: stored, fileUrl: stored })} />);
    await waitFor(() => expect(screen.getByTestId('thumbnail')).toBeInTheDocument());
    expect(screen.queryByText('Large file: preview not shown')).not.toBeInTheDocument();
    second.unmount();
    render(<InlinePartCard {...baseProps({ rawFile: undefined, fileSizeBytes: 60_000_000, thumbnailUrl: stored, fileUrl: stored })} />);
    expect(screen.getByText('Large file: preview not shown')).toBeInTheDocument();
    expect(screen.queryByTestId('thumbnail')).not.toBeInTheDocument();
  });

  it('a normal file keeps the 3D thumbnail', () => {
    render(<InlinePartCard {...baseProps()} />);
    expect(screen.queryByText('Large file: preview not shown')).not.toBeInTheDocument();
    expect(screen.getByTestId('thumbnail')).toBeInTheDocument();
  });

  // The placeholder names the file, so the line under the thumbnail doesn't
  // (#692); a normal file is named once, under its thumbnail.
  it('names the file exactly once, with or without the large-file placeholder', () => {
    const { unmount } = render(<InlinePartCard {...baseProps({ rawFile: sizedFile(60_000_000) })} />);
    expect(screen.getByTestId('large-file-preview')).toBeInTheDocument();
    expect(screen.getAllByText('housing.stl')).toHaveLength(1);
    unmount();
    render(<InlinePartCard {...baseProps()} />);
    expect(screen.queryByTestId('large-file-preview')).not.toBeInTheDocument();
    expect(screen.getAllByText('housing.stl')).toHaveLength(1);
  });
});

describe('a part too large for the automatic checks (flag on)', () => {
  it('skips the DFM upload and routes the part to engineers when pricing says LARGE_FILE', async () => {
    mockGetUploadConfig.mockResolvedValue(FLAG_ON);
    mockCalculatePrice.mockRejectedValue({
      response: { status: 422, data: { detail: { code: 'LARGE_FILE', message: LARGE_FILE_MESSAGE, requiresManualReview: true } } },
    });
    const onPriceFailed = vi.fn();
    render(<Harness {...baseProps({ rawFile: sizedFile(60_000_000), onPriceFailed })} />);
    await waitFor(() => expect(mockGetUploadConfig).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 0));

    driveToCalculate();
    await waitFor(() => expect(onPriceFailed).toHaveBeenCalledWith(LARGE_FILE_MESSAGE, true));
    // Leaving the material step would normally run DFM with the file's bytes.
    expect(mockAnalyzeDfm).not.toHaveBeenCalled();
    // The upload got a signal and a progress callback (the direct path).
    const [, , options] = mockUploadFiles.mock.calls[0];
    expect(options.signal).toBeInstanceOf(AbortSignal);
    expect(typeof options.onProgress).toBe('function');
  });

  it('at exactly the auto-price limit, the card shows the large-file message, not a DFM report', async () => {
    mockGetUploadConfig.mockResolvedValue(FLAG_ON);
    render(<Harness {...baseProps({ rawFile: sizedFile(50_000_000) })} />);
    await waitFor(() => expect(mockGetUploadConfig).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 0));
    fireEvent.click(screen.getByText('FDM'));
    fireEvent.click(screen.getByText('Next'));
    fireEvent.click(screen.getByText('Next'));
    expect(await screen.findByText(LARGE_FILE_MESSAGE)).toBeInTheDocument();
    expect(mockAnalyzeDfm).not.toHaveBeenCalled();
  });

  it('with the flag off, a 20 MB part still gets its DFM check', async () => {
    render(<Harness {...baseProps({ rawFile: sizedFile(20_000_000) })} />);
    fireEvent.click(screen.getByText('FDM'));
    fireEvent.click(screen.getByText('Next'));
    fireEvent.click(screen.getByText('Next'));
    await waitFor(() => expect(mockAnalyzeDfm).toHaveBeenCalledTimes(1));
  });
});

describe('a 30-50 MB part (flag on): priced automatically from its stored copy', () => {
  const SLICED = {
    quoteLineId: 'q1', unit_price: 120, total_price: 120, charges: [], fitReport: [], dfmVerdict: 'pass',
    slicer: { printTimeSeconds: 3600, filamentGrams: 40, filamentMeters: 13, layers: 200, massGrams: 40 },
    geometry: { volumeMm3: 30000, boundingBox: [50, 50, 50], triangleCount: 900000, isManifold: true },
  };
  beforeEach(() => mockCalculatePrice.mockResolvedValue(SLICED));

  it('just under the limit: priced, and the card skips its own DFM report (one request cannot carry it)', async () => {
    mockGetUploadConfig.mockResolvedValue(FLAG_ON);
    const onPriceCalculated = vi.fn();
    const onPriceFailed = vi.fn();
    render(<Harness {...baseProps({ rawFile: sizedFile(49_999_999), onPriceCalculated, onPriceFailed })} />);
    await waitFor(() => expect(mockGetUploadConfig).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 0));

    driveToCalculate();
    await waitFor(() => expect(onPriceCalculated).toHaveBeenCalled());
    expect(onPriceFailed).not.toHaveBeenCalled();
    expect(mockCalculatePrice.mock.calls[0][0].uploadedFileId).toBe('https://files.example.com/api/files/quote/x.stl');
    expect(mockAnalyzeDfm).not.toHaveBeenCalled();
    expect(screen.getByText(DFM_REPORT_TOO_LARGE_MESSAGE)).toBeInTheDocument();
    expect(screen.queryByText(LARGE_FILE_MESSAGE)).not.toBeInTheDocument();
  });

  it('a reloaded 40 MB part is priced without downloading it into the browser', async () => {
    mockGetUploadConfig.mockResolvedValue(FLAG_ON);
    const stored = 'https://x/api/files/quote/' + 'ef'.repeat(32) + '.stl';
    const fetchSpy = vi.fn(async () => new Response('solid x'));
    window.fetch = fetchSpy as any;
    const onPriceCalculated = vi.fn();
    render(<Harness {...baseProps({ rawFile: undefined, fileSizeBytes: 40_000_000, thumbnailUrl: stored, fileUrl: stored, onPriceCalculated })} />);
    await waitFor(() => expect(mockGetUploadConfig).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 0));
    driveToCalculate();
    await waitFor(() => expect(onPriceCalculated).toHaveBeenCalled());
    expect(mockCalculatePrice.mock.calls[0][0].uploadedFileId).toBe(stored);
    // Only the 3D thumbnail may fetch it (40 MB is under the preview limit).
    expect(fetchSpy.mock.calls.filter((c: any[]) => String(c[0]).includes('/api/files/'))).toHaveLength(0);
    expect(mockUploadFiles).not.toHaveBeenCalled();
  });
});

describe('upload progress bar', () => {
  it('shows the percentage as it updates, and Cancel stops the upload', async () => {
    let report: (p: { percent: number; loaded: number; total: number }) => void = () => {};
    mockUploadFiles.mockImplementation((_files: File[], _legacy: unknown, opts: { signal: AbortSignal; onProgress: typeof report }) =>
      new Promise((_resolve, reject) => {
        report = opts.onProgress;
        opts.signal.addEventListener('abort', () => reject(new UploadCancelledError()));
      }));
    render(<Harness {...baseProps({ rawFile: sizedFile(40_000_000) })} />);
    driveToCalculate();
    await waitFor(() => expect(mockUploadFiles).toHaveBeenCalled());

    report({ percent: 25, loaded: 10_000_000, total: 40_000_000 });
    await waitFor(() => expect(screen.getByText('25%')).toBeInTheDocument());
    report({ percent: 60, loaded: 24_000_000, total: 40_000_000 });
    await waitFor(() => expect(screen.getByText('60%')).toBeInTheDocument());
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '60');

    fireEvent.click(screen.getByRole('button', { name: /cancel/i }));
    await waitFor(() => expect(screen.getByText('Upload cancelled.')).toBeInTheDocument());
    expect(screen.queryByTestId('upload-progress')).not.toBeInTheDocument();
    expect(mockCalculatePrice).not.toHaveBeenCalled();
  });
});

// Security review P1: a reloaded part (no file in memory) once read as size
// 0, so the card loaded its preview and Calculate downloaded the whole file
// before the server's 422.
describe('a reloaded part (no file in memory)', () => {
  const stored = 'https://x/api/files/quote/' + 'ab'.repeat(32) + '.stl';

  async function calculateWithoutDownload(props: Partial<InlinePartCardProps>) {
    mockGetUploadConfig.mockResolvedValue(FLAG_ON);
    mockCalculatePrice.mockRejectedValue({
      response: { status: 422, data: { detail: { code: 'LARGE_FILE', message: LARGE_FILE_MESSAGE } } },
    });
    const fetchSpy = vi.fn(async () => new Response('solid x'));
    window.fetch = fetchSpy as any;
    const onPriceFailed = vi.fn();
    render(<Harness {...baseProps({ rawFile: undefined, thumbnailUrl: stored, fileUrl: stored, onPriceFailed, ...props })} />);
    await waitFor(() => expect(mockGetUploadConfig).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByTestId('thumbnail')).not.toBeInTheDocument();
    driveToCalculate();
    await waitFor(() => expect(onPriceFailed).toHaveBeenCalledWith(LARGE_FILE_MESSAGE, true));
    expect(mockCalculatePrice.mock.calls[0][0].uploadedFileId).toBe(stored);
    expect(fetchSpy).not.toHaveBeenCalled(); // the 300 MB file was never fetched
    expect(mockUploadFiles).not.toHaveBeenCalled();
  }

  it('with a large stored size: no preview, and Calculate gets the 422 without downloading', async () => {
    await calculateWithoutDownload({ fileSizeBytes: 250_000_000 });
    expect(screen.getByText('Large file: preview not shown')).toBeInTheDocument();
  });

  it('size unknown, direct uploads on: the same safety net', async () => {
    await calculateWithoutDownload({ fileSizeBytes: undefined });
    expect(screen.getByText('Preview not shown: file size unknown')).toBeInTheDocument();
  });

  it('size unknown, direct uploads off: the preview loads as before', async () => {
    render(<InlinePartCard {...baseProps({ rawFile: undefined, thumbnailUrl: stored, fileUrl: stored })} />);
    await waitFor(() => expect(screen.getByTestId('thumbnail')).toBeInTheDocument());
  });
});
