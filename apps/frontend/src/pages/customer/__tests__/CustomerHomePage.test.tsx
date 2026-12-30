import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import axios from 'axios';
import CustomerHomePage from '../CustomerHomePage';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useProjectStore } from '@/store/projectStore';
import { useCustomerAuthStore } from '@/store/authStore';
import { toast } from '@/hooks/use-toast';
import { apiClient, resetUploadConfigCache, uploadFiles } from '@/lib/api';
import { FILE_TOO_LARGE_MESSAGE, FILES_TOO_LARGE_MESSAGE, FORWARD_MAX_BYTES } from '@/lib/uploadLimits';

const mockNavigate = vi.fn();
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<any>('react-router-dom');
  return {
    ...actual,
    useNavigate: () => mockNavigate,
    useSearchParams: () => [new URLSearchParams(), vi.fn()],
  };
});

const mockMaterials: any[] = [];
const mockProcesses: any[] = [];
const mockInfillOptions: any[] = [];
const mockPrecisionOptions: any[] = [];

const mockRefData = {
  materials: mockMaterials,
  processes: mockProcesses,
  infillOptions: mockInfillOptions,
  precisionOptions: mockPrecisionOptions,
  isLoading: false,
  isError: false,
};

vi.mock('@/hooks/useReferenceData', () => ({
  useAllReferenceData: () => mockRefData,
}));

vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/api')>()),
  uploadFiles: vi.fn().mockResolvedValue({ files: [] }),
  analyzeDFM: vi.fn().mockResolvedValue({}),
  getAuthHeaders: vi.fn(() => ({ Authorization: 'Bearer test-token' })),
}));

vi.mock('@/lib/blobRegistry', () => ({
  LocalFileCache: {
    getFile: vi.fn().mockResolvedValue(undefined),
    saveFile: vi.fn().mockResolvedValue(undefined),
    deleteFile: vi.fn().mockResolvedValue(undefined),
    clearOldFiles: vi.fn().mockResolvedValue(undefined),
  },
  getCleanModelUrl: (url: string) => url,
  isBlobUrlAlive: () => false,
}));

vi.mock('@/hooks/use-toast', () => ({
  toast: vi.fn(),
}));

// Mock InlinePartCard to cleanly test CustomerHomePage's wiring of single-item order confirmation
vi.mock('@/components/parts/InlinePartCard', () => ({
  InlinePartCard: ({ id, onPlaceOrder, isConfirmLoading }: any) => (
    <div data-testid={`inline-part-card-${id}`}>
      <button
        id={`btn-confirm-${id}`}
        data-testid={`btn-confirm-${id}`}
        onClick={onPlaceOrder}
        disabled={isConfirmLoading}
      >
        {isConfirmLoading ? 'Confirming...' : 'Confirm'}
      </button>
    </div>
  ),
}));

function makeMockJobItem(id: string, quoteLineId: string, name: string) {
  return {
    id,
    file: {
      id: `file-${id}`,
      name,
      size: 1024,
      type: 'model/stl',
      url: `https://files.example.com/${name}`,
      uploadedAt: new Date(),
      geometryHash: `hash-${id}`,
      volumeMm3: 1000,
      surfaceAreaMm2: 500,
      boundingBox: [10, 10, 10] as [number, number, number],
      triangleCount: 100,
      isManifold: true,
      analysisStatus: 'ready' as const,
      dfm: {
        printability_score: 0.9,
      },
    },
    config: {
      materialId: 'mat-1',
      color: 'Black',
      infillPercent: 20,
      precisionId: 'norm',
      quantity: 1,
      selectedProcessKey: 'fdm',
      rotationXDeg: 0,
      rotationYDeg: 0,
      rotationZDeg: 0,
    },
    pricing: {
      quoteLineId,
      totalPrice: 150,
      dfmVerdict: 'pass',
    },
    revision: 1,
    existsInLibrary: false,
    addedAt: new Date(),
  };
}

describe('CustomerHomePage — Single-Item Confirm Order Flow (PR #152)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();

    const projectId = 'proj-session-1';

    useCustomerAuthStore.setState({
      user: { id: 'cust-user-1', email: 'user@example.com' } as any,
    });

    useProjectStore.setState({
      activeSessionProjectId: projectId,
      projects: [
        {
          id: projectId,
          name: 'Test Project',
          status: 'configuring',
          items: [],
          totalPrice: 300,
        } as any,
      ],
    });

    useCustomerJobStore.setState({
      currentJob: {
        id: projectId,
        status: 'configuring',
        items: [
          makeMockJobItem('item-1', 'ql-item-1', 'bracket.stl') as any,
          makeMockJobItem('item-2', 'ql-item-2', 'gear.stl') as any,
        ],
        createdAt: new Date(),
        updatedAt: new Date(),
      },
    });
  });

  // #343: the page acts once for the whole project. These keep #152's
  // guarantees (one confirm-order, correct payload, no double submit) for the
  // single Continue that replaced the per-card Confirm buttons.
  const openAndConfirm = async () => {
    fireEvent.click(screen.getByRole('button', { name: /^continue to checkout$/i }));
    fireEvent.click(await screen.findByRole('button', { name: /^confirm$/i }));
  };

  it('Continue sends exactly 1 POST to /api/customers/confirm-order with every ticked ready part and createNewOrder: false', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ id: 'ord-101', orderId: 'ord-101', orderNumber: 'ORD-101' }),
    } as any);

    render(<CustomerHomePage />);
    await openAndConfirm();

    await waitFor(() => expect(fetchSpy).toHaveBeenCalledTimes(1));
    const [calledUrl, calledOptions] = fetchSpy.mock.calls[0];
    expect(calledUrl).toContain('/api/customers/confirm-order');
    expect(calledOptions?.method).toBe('POST');
    const body = JSON.parse(calledOptions?.body as string);
    expect(body.createNewOrder).toBe(false);
    expect(body.items).toEqual([
      { quoteLineId: 'ql-item-1', quantity: 1 },
      { quoteLineId: 'ql-item-2', quantity: 1 },
    ]);
    await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith('/checkout?orderId=ord-101'));
  });

  it('clicking again while the order is in flight still sends exactly 1 request', async () => {
    let resolveResponse: (val: any) => void;
    const pending = new Promise((resolve) => { resolveResponse = resolve; });
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementationOnce(() => pending as any);

    render(<CustomerHomePage />);
    await openAndConfirm();
    await waitFor(() => expect(fetchSpy).toHaveBeenCalledTimes(1));

    // In flight: Continue is disabled, so more clicks do nothing.
    const continueBtn = document.getElementById('btn-project-continue') as HTMLButtonElement;
    expect(continueBtn).toBeDisabled();
    fireEvent.click(continueBtn);
    fireEvent.click(continueBtn);

    resolveResponse!({ ok: true, status: 200, json: async () => ({ id: 'ord-101', orderId: 'ord-101', orderNumber: 'ORD-101' }) });
    await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith('/checkout?orderId=ord-101'));
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });

  it('an unticked part is left out of the single request', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ id: 'ord-102', orderId: 'ord-102', orderNumber: 'ORD-102' }),
    } as any);

    render(<CustomerHomePage />);
    fireEvent.click(screen.getByRole('checkbox', { name: /include gear/i }));
    await openAndConfirm();

    await waitFor(() => expect(fetchSpy).toHaveBeenCalledTimes(1));
    const body = JSON.parse(fetchSpy.mock.calls[0][1]?.body as string);
    expect(body.items.map((i: any) => i.quoteLineId)).toEqual(['ql-item-1']);
  });

  it('disables Continue when any item needs recalculation', () => {
    const items = [
      makeMockJobItem('item-1', 'ql-1', 'Part 1.stl'),
      makeMockJobItem('item-2', 'ql-2', 'Part 2.stl'),
    ];
    items[1].file.analysisStatus = 'needs_recalculation' as any;

    useCustomerJobStore.getState().setCurrentJob({
      id: 'job-1',
      status: 'configuring',
      items: items as any,
    } as any);

    render(<CustomerHomePage />);

    expect(document.getElementById('btn-project-continue')).toBeDisabled();
  });
});

describe('CustomerHomePage — the upload limit (Metorite 1569)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('the drop zone says 30 MB', () => {
    render(<CustomerHomePage />);
    expect(screen.getByText('Maximum file size: 30 MB')).toBeInTheDocument();
    expect(screen.queryByTestId('auto-price-note')).not.toBeInTheDocument();
  });

  // Metorite 1588: with direct uploads on, the box gives the upload limit
  // and the backend's auto-price limit (GET /upload/config), never a number
  // written into the page.
  it('with direct uploads on: 300 MB, and files over the auto-price limit are priced by our team', async () => {
    resetUploadConfigCache();
    const original = apiClient.get.bind(apiClient);
    const spy = vi.spyOn(apiClient, 'get').mockImplementation(((url: string, ...rest: any[]) =>
      url === '/upload/config'
        ? Promise.resolve({ data: {
            directUploadEnabled: true, maxDirectUploadBytes: 300_000_000, forwardMaxBytes: FORWARD_MAX_BYTES,
            autoPriceMaxBytes: 45_000_000, chunkSizeBytes: 8 * 1024 * 1024,
          } })
        : original(url, ...rest)) as any);
    try {
      render(<CustomerHomePage />);
      expect(await screen.findByText('Maximum file size: 300 MB')).toBeInTheDocument();
      expect(screen.getByTestId('auto-price-note')).toHaveTextContent('Files over 45 MB are priced by our team.');
    } finally {
      spy.mockRestore();
      resetUploadConfigCache();
    }
  });

  const sized = (name: string, size: number) => {
    const f = new File(['x'], name);
    Object.defineProperty(f, 'size', { value: size });
    return f;
  };

  it('two oversized files get one toast in the plural', async () => {
    const { container } = render(<CustomerHomePage />);
    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [sized('a.stl', 31_000_000), sized('b.stl', 40_000_000)] } });

    await waitFor(() => expect(toast).toHaveBeenCalledTimes(1));
    expect(toast).toHaveBeenCalledWith(
      expect.objectContaining({ title: "2 files can't be added", description: FILES_TOO_LARGE_MESSAGE, variant: 'destructive' }),
    );
    expect(FILES_TOO_LARGE_MESSAGE).toMatch(/^These files are larger than 30 MB/);
    expect(uploadFiles).not.toHaveBeenCalled();
    expect(screen.queryByText('Name Your Files')).toBeNull();
  });

  it('a 31 MB file is refused before upload, with the clear message', async () => {
    const { container } = render(<CustomerHomePage />);
    const big = new File(['x'], 'big.stl');
    Object.defineProperty(big, 'size', { value: 31_000_000 });
    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [big] } });

    await waitFor(() =>
      expect(toast).toHaveBeenCalledWith(
        expect.objectContaining({ title: "big.stl can't be added", description: FILE_TOO_LARGE_MESSAGE, variant: 'destructive' }),
      ),
    );
    expect(toast).toHaveBeenCalledTimes(1);
    expect(FILE_TOO_LARGE_MESSAGE).toMatch(/^This file is larger than 30 MB/);
    expect(uploadFiles).not.toHaveBeenCalled();
    // Not asked to name a file that can't be uploaded.
    expect(screen.queryByText('Name Your Files')).toBeNull();
  });
});
