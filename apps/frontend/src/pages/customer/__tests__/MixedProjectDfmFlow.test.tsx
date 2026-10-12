import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import CustomerHomePage, {
  classifyJobItem,
  extractDfmReasons,
  normalizeScore,
} from '../CustomerHomePage';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useProjectStore } from '@/store/projectStore';
import { useCustomerAuthStore } from '@/store/authStore';

const mockNavigate = vi.fn();
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<any>('react-router-dom');
  return {
    ...actual,
    useNavigate: () => mockNavigate,
    useSearchParams: () => [new URLSearchParams(), vi.fn()],
  };
});

const mockRefData = {
  materials: [{ id: 'mat-pla', name: 'PLA', pricePerGram: 2 }],
  processes: [{ id: 'fdm', name: 'FDM' }],
  infillOptions: [],
  precisionOptions: [],
  isLoading: false,
  isError: false,
};

vi.mock('@/hooks/useReferenceData', () => ({
  useAllReferenceData: () => mockRefData,
}));

vi.mock('@/lib/api', () => ({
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

vi.mock('@/components/parts/InlinePartCard', () => ({
  InlinePartCard: ({ id, name, onPlaceOrder, onGetHelp, isConfirmLoading, isHelpLoading }: any) => (
    <div data-testid={`inline-part-card-${id}`}>
      <span>{name}</span>
      <button
        id={`btn-confirm-${id}`}
        data-testid={`btn-confirm-${id}`}
        onClick={onPlaceOrder}
        disabled={isConfirmLoading}
      >
        Confirm
      </button>
      <button
        id={`btn-help-${id}`}
        data-testid={`btn-help-${id}`}
        onClick={() => onGetHelp('Need engineering guidance')}
        disabled={isHelpLoading}
      >
        Get Help
      </button>
    </div>
  ),
}));

function makeMockItem(options: {
  id: string;
  name: string;
  quoteLineId?: string;
  totalPrice?: number;
  dfmVerdict?: string;
  dfmScore?: number;
  analysisStatus?: 'ready' | 'needs_recalculation' | 'analyzing' | 'error';
  dfm?: any;
}) {
  return {
    id: options.id,
    file: {
      id: `file-${options.id}`,
      name: options.name,
      size: 2048,
      type: 'model/stl',
      url: `https://files.example.com/${options.name}`,
      uploadedAt: new Date(),
      volumeMm3: 1500,
      surfaceAreaMm2: 600,
      boundingBox: [20, 20, 20] as [number, number, number],
      triangleCount: 500,
      isManifold: true,
      analysisStatus: options.analysisStatus ?? 'ready',
      dfm: options.dfm ?? { printability_score: 0.85 },
    },
    config: {
      materialId: 'mat-pla',
      color: 'White',
      infillPercent: 20,
      precisionId: 'norm',
      quantity: 1,
      selectedProcessKey: 'fdm',
      rotationXDeg: 0,
      rotationYDeg: 0,
      rotationZDeg: 0,
    },
    pricing: options.totalPrice !== undefined
      ? {
          quoteLineId: options.quoteLineId ?? `ql-${options.id}`,
          totalPrice: options.totalPrice,
          unitPrice: options.totalPrice,
          dfmVerdict: options.dfmVerdict ?? 'pass',
          dfmScore: options.dfmScore ?? 85,
        }
      : undefined,
    revision: 1,
    existsInLibrary: false,
    addedAt: new Date(),
  };
}

describe('Mixed Project DFM Grading & Helpers', () => {
  it('correctly normalizes 0-1 and 0-100 scores', () => {
    expect(normalizeScore(0.85)).toBe(85);
    expect(normalizeScore(92)).toBe(92);
    expect(normalizeScore(undefined)).toBeUndefined();
  });

  it('classifies items into ready, review, and pricing groups', () => {
    // 1. Ready item
    const readyItem = makeMockItem({ id: '1', name: 'pass.stl', dfmVerdict: 'pass', dfmScore: 90, totalPrice: 100 });
    expect(classifyJobItem(readyItem)).toBe('ready');

    // 2. Warn/surcharge item -> ready
    const warnItem = makeMockItem({ id: '2', name: 'warn.stl', dfmVerdict: 'warn', dfmScore: 82, totalPrice: 120 });
    expect(classifyJobItem(warnItem)).toBe('ready');

    // 3. Consult item -> review
    const consultItem = makeMockItem({ id: '3', name: 'consult.stl', dfmVerdict: 'consult', dfmScore: 70, totalPrice: 150 });
    expect(classifyJobItem(consultItem)).toBe('review');

    // 4. Block item -> review
    const blockItem = makeMockItem({ id: '4', name: 'block.stl', dfmVerdict: 'block', dfmScore: 40, totalPrice: 200 });
    expect(classifyJobItem(blockItem)).toBe('review');

    // 5. Unpriced or recalculating item -> pricing
    const recalculatingItem = makeMockItem({ id: '5', name: 'recalc.stl', analysisStatus: 'needs_recalculation', totalPrice: 100 });
    expect(classifyJobItem(recalculatingItem)).toBe('pricing');

    const unpricedItem = makeMockItem({ id: '6', name: 'unpriced.stl' });
    expect(classifyJobItem(unpricedItem)).toBe('pricing');
  });

  it('extracts human-readable DFM reasons with descriptive feedback', () => {
    const item = makeMockItem({
      id: 'flagged-1',
      name: 'flawed.stl',
      dfmVerdict: 'consult',
      dfmScore: 65,
      totalPrice: 100,
      dfm: {
        thin_wall: { thin_wall_percentage: 12.5 },
        overhang: { overhang_percentage: 24.0 },
      },
    });

    const reasons = extractDfmReasons(item);
    expect(reasons.some((r) => r.includes('Thin walls detected'))).toBe(true);
    expect(reasons.some((r) => r.includes('Significant overhangs detected'))).toBe(true);
  });

  it('provides fallback reason when no specific check details exist', () => {
    const item = makeMockItem({
      id: 'fallback-1',
      name: 'complex.stl',
      dfmVerdict: 'consult',
      dfmScore: 85,
      totalPrice: 100,
      dfm: {},
    });

    const reasons = extractDfmReasons(item);
    expect(reasons).toContain('This geometry requires engineering review before manufacturing');
  });
});

describe('Mixed Project CustomerHomePage Flow (PR #343)', () => {
  const projectId = 'mixed-proj-1';

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();

    useCustomerAuthStore.setState({
      user: { id: 'cust-1', email: 'customer@example.com' } as any,
    });

    useProjectStore.setState({
      activeSessionProjectId: projectId,
      projects: [
        {
          id: projectId,
          backendId: projectId,
          accessToken: 'proj-token-xyz',
          name: 'Mixed Batch Project',
          status: 'configuring',
          items: [],
          totalPrice: 500,
        } as any,
      ],
    });
  });

  it('renders ready and review sections and enables dual actions in a mixed project', async () => {
    const readyItem = makeMockItem({
      id: 'ready-1',
      name: 'Bracket.stl',
      quoteLineId: 'ql-ready-1',
      totalPrice: 200,
      dfmVerdict: 'pass',
      dfmScore: 95,
    });

    const reviewItem = makeMockItem({
      id: 'review-1',
      name: 'Impeller.stl',
      quoteLineId: 'ql-review-1',
      totalPrice: 300,
      dfmVerdict: 'consult',
      dfmScore: 65,
      dfm: {
        thin_wall: { thin_wall_percentage: 8.5 },
      },
    });

    useCustomerJobStore.setState({
      currentJob: {
        id: projectId,
        status: 'configuring',
        items: [readyItem, reviewItem] as any,
        createdAt: new Date(),
        updatedAt: new Date(),
      },
    });

    render(<CustomerHomePage />);

    // Check headings
    expect(screen.getByText('Ready to Order')).toBeInTheDocument();
    expect(screen.getByText('Needs Engineering Review')).toBeInTheDocument();

    // Check DFM reason displayed
    expect(screen.getByText(/Thin walls detected/)).toBeInTheDocument();

    // Action 1: "Order 1 ready part" button must be enabled
    const orderReadyBtn = screen.getByRole('button', { name: /order 1 ready part/i });
    expect(orderReadyBtn).toBeEnabled();

    // Action 2: "Get Quote for Entire Project" must also be enabled
    const getQuoteBtn = screen.getByRole('button', { name: /get quote for entire project/i });
    expect(getQuoteBtn).toBeEnabled();
  });

  it('clicking "Order 1 ready part" confirms only the ready item via confirm-order', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        orderId: 'ord-ready-only',
        orderNumber: 'ORD-READY',
      }),
    } as any);

    const readyItem = makeMockItem({
      id: 'ready-1',
      name: 'Bracket.stl',
      quoteLineId: 'ql-ready-1',
      totalPrice: 200,
      dfmVerdict: 'pass',
      dfmScore: 95,
    });

    const reviewItem = makeMockItem({
      id: 'review-1',
      name: 'Impeller.stl',
      quoteLineId: 'ql-review-1',
      totalPrice: 300,
      dfmVerdict: 'consult',
      dfmScore: 65,
    });

    useCustomerJobStore.setState({
      currentJob: {
        id: projectId,
        status: 'configuring',
        items: [readyItem, reviewItem] as any,
        createdAt: new Date(),
        updatedAt: new Date(),
      },
    });

    render(<CustomerHomePage />);

    const orderReadyBtn = screen.getByRole('button', { name: /order 1 ready part/i });
    fireEvent.click(orderReadyBtn);

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledTimes(1);
    });

    const [calledUrl, calledOptions] = fetchSpy.mock.calls[0];
    expect(calledUrl).toContain('/api/customers/confirm-order');

    const body = JSON.parse(calledOptions?.body as string);
    expect(body.items).toHaveLength(1);
    expect(body.items[0].quoteLineId).toBe('ql-ready-1');

    await waitFor(() => {
      expect(mockNavigate).toHaveBeenCalledWith('/checkout?orderId=ord-ready-only');
    });
  });

  it('clicking "Get Quote for Entire Project" invokes requestProjectQuote and creates no order/payment', async () => {
    const requestQuoteSpy = vi.fn().mockResolvedValue({ id: projectId, status: 'needs_help' });
    const syncToBackendSpy = vi.fn().mockResolvedValue(true);

    useProjectStore.setState({
      activeSessionProjectId: projectId,
      projects: [
        {
          id: projectId,
          backendId: projectId,
          accessToken: 'proj-token-xyz',
          name: 'Mixed Batch Project',
          status: 'configuring',
          items: [],
          totalPrice: 500,
        } as any,
      ],
      requestProjectQuote: requestQuoteSpy,
      syncToBackend: syncToBackendSpy,
    });

    const fetchSpy = vi.spyOn(globalThis, 'fetch');

    const readyItem = makeMockItem({
      id: 'ready-1',
      name: 'Bracket.stl',
      quoteLineId: 'ql-ready-1',
      totalPrice: 200,
      dfmVerdict: 'pass',
    });

    const reviewItem = makeMockItem({
      id: 'review-1',
      name: 'Impeller.stl',
      quoteLineId: 'ql-review-1',
      totalPrice: 300,
      dfmVerdict: 'block',
    });

    useCustomerJobStore.setState({
      currentJob: {
        id: projectId,
        status: 'configuring',
        items: [readyItem, reviewItem] as any,
        createdAt: new Date(),
        updatedAt: new Date(),
      },
    });

    render(<CustomerHomePage />);

    const getQuoteBtn = screen.getByRole('button', { name: /get quote for entire project/i });
    fireEvent.click(getQuoteBtn);

    await waitFor(() => {
      expect(syncToBackendSpy).toHaveBeenCalledWith(projectId);
      expect(requestQuoteSpy).toHaveBeenCalledWith(projectId);
    });

    // Confirm-order was NEVER called!
    expect(fetchSpy).not.toHaveBeenCalled();
    // Did NOT navigate to checkout!
    expect(mockNavigate).not.toHaveBeenCalled();
  });

  it('unified Get Help retains part in configurator and calls requestItemHelp on active project', async () => {
    const requestItemHelpSpy = vi.fn().mockResolvedValue({ id: projectId, status: 'needs_help' });
    const syncToBackendSpy = vi.fn().mockResolvedValue(true);

    useProjectStore.setState({
      activeSessionProjectId: projectId,
      projects: [
        {
          id: projectId,
          backendId: projectId,
          accessToken: 'proj-token-xyz',
          name: 'Mixed Batch Project',
          status: 'configuring',
          items: [],
          totalPrice: 300,
        } as any,
      ],
      requestItemHelp: requestItemHelpSpy,
      syncToBackend: syncToBackendSpy,
    });

    const reviewItem = makeMockItem({
      id: 'review-1',
      name: 'Impeller.stl',
      quoteLineId: 'ql-review-1',
      totalPrice: 300,
      dfmVerdict: 'consult',
    });

    useCustomerJobStore.setState({
      currentJob: {
        id: projectId,
        status: 'configuring',
        items: [reviewItem] as any,
        createdAt: new Date(),
        updatedAt: new Date(),
      },
    });

    render(<CustomerHomePage />);

    const helpBtn = screen.getByTestId('btn-help-review-1');
    fireEvent.click(helpBtn);

    await waitFor(() => {
      expect(syncToBackendSpy).toHaveBeenCalledWith(projectId);
      expect(requestItemHelpSpy).toHaveBeenCalledWith(projectId, 'review-1', 'Need engineering guidance');
    });

    // Part was NOT removed!
    const jobItems = useCustomerJobStore.getState().currentJob?.items;
    expect(jobItems).toHaveLength(1);
    expect(jobItems?.[0].id).toBe('review-1');
  });
});
