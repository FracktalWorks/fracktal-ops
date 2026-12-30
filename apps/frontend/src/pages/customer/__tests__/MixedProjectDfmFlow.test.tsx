import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import CustomerHomePage, {
  DFM_BLOCKED_MESSAGE,
  classifyJobItem,
  extractDfmReasons,
  friendlyReviewReason,
  getProjectItemGroup,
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

vi.mock('@/components/parts/InlinePartCard', () => ({
  InlinePartCard: ({ id, name, onPlaceOrder, onGetHelp, onPriceFailed, isConfirmLoading, isHelpLoading }: any) => (
    <div data-testid={`inline-part-card-${id}`}>
      <button
        data-testid={`btn-fail-price-${id}`}
        onClick={() => onPriceFailed?.('This mesh is not watertight and has 309,223 triangles, above the 20,000-triangle limit for non-watertight meshes. Repair the mesh and re-upload.', true)}
      >
        fail
      </button>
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

  it('asking an engineer moves a ready part to review, with the question (#379)', () => {
    const ready = makeMockItem({ id: '7', name: 'bracket.stl' });
    const asked = { ...ready, config: { ...(ready as any).config, askedEngineer: true, customerNote: 'Can this be nylon?' } };
    expect(classifyJobItem(asked)).toBe('review');
    expect(extractDfmReasons(asked)[0]).toBe('Your question: Can this be nylon?');
  });

  it('a part the server refused to price goes to engineers, with a plain reason', () => {
    const refused = { ...makeMockItem({ id: '9', name: 'croc.stl' }), config: { reviewReason: 'This mesh is not watertight and has 309,223 triangles, above the 20,000-triangle limit.' } };
    expect(classifyJobItem(refused)).toBe('review');
    expect(extractDfmReasons(refused)).toEqual(["Couldn't be priced automatically: the mesh has gaps and is very detailed (309,223 triangles)"]);
    expect(friendlyReviewReason('Slicer failed: bad header. Retry later.')).toBe("Couldn't be priced automatically: Slicer failed: bad header.");
    // #232: a slice that runs out of time goes to engineers with a plain reason.
    expect(friendlyReviewReason('This part takes too long to slice automatically with these settings, so it needs a manual review.'))
      .toBe("Couldn't be priced automatically: slicing it takes too long with these settings");
  });

  // Metorite 1588: parts the server routes to engineers without a slice keep
  // the server's own words.
  it('a part too large to price automatically, or blocked by DFM, keeps the server message', () => {
    for (const reason of [
      'This file is large, so our team will price it and get back to you shortly.',
      "This part needs an engineer's review before we can price it.",
    ]) {
      const item = { ...makeMockItem({ id: '11', name: 'big.stl' }), config: { reviewReason: reason } };
      expect(classifyJobItem(item)).toBe('review');
      expect(extractDfmReasons(item)).toEqual([reason]);
    }
    expect(DFM_BLOCKED_MESSAGE).toBe("This part needs an engineer's review before we can price it.");
  });

  it('review lines show the server reasons from Calculate', () => {
    const item: any = makeMockItem({ id: '10', name: 'thin.stl', dfmVerdict: 'consult', totalPrice: 90, dfm: {} });
    item.pricing.dfmReasons = ['Wall thickness 0.6 mm is below 0.8 mm for PLA'];
    expect(extractDfmReasons(item)[0]).toBe('Wall thickness 0.6 mm is below 0.8 mm for PLA');
  });

  it('a price restored without a verdict or quote line needs a fresh Calculate, not engineers', () => {
    const restored: any = makeMockItem({ id: '11', name: 'restored.stl', totalPrice: 120 });
    restored.pricing.dfmVerdict = undefined;
    expect(classifyJobItem(restored)).toBe('pricing');
    const noQuote: any = makeMockItem({ id: '12', name: 'noquote.stl', totalPrice: 120, dfmVerdict: 'pass' });
    noQuote.pricing.quoteLineId = undefined;
    expect(classifyJobItem(noQuote)).toBe('pricing');
  });

  it('groups by the server verdict, never by score (#343 review)', () => {
    // The server lets a warn/score-60 part through checkout, so it is ready.
    const lowScoreWarn = makeMockItem({ id: '7', name: 'warn60.stl', dfmVerdict: 'warn', dfmScore: 60, totalPrice: 90 });
    expect(classifyJobItem(lowScoreWarn)).toBe('ready');
    // A consult part with a high score still goes to engineers.
    const highScoreConsult = makeMockItem({ id: '8', name: 'consult95.stl', dfmVerdict: 'consult', dfmScore: 95, totalPrice: 90 });
    expect(classifyJobItem(highScoreConsult)).toBe('review');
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

  describe('getProjectItemGroup helper (#343 review)', () => {
    it('groups a warn verdict with a score below 80 as ready', () => {
      const group = getProjectItemGroup({
        dfmVerdict: 'warn',
        dfmScore: 60,
      });

      expect(group).toBe('ready');
    });

    it('missing or undefined verdict is configuring', () => {
      expect(getProjectItemGroup(undefined)).toBe('configuring');
      expect(getProjectItemGroup({} as any)).toBe('configuring');
      expect(getProjectItemGroup({ dfmScore: 90 })).toBe('configuring');
    });

    it('pass verdict is ready', () => {
      expect(getProjectItemGroup({ dfmVerdict: 'pass', dfmScore: 95 })).toBe('ready');
    });

    it('warn verdict is ready', () => {
      expect(getProjectItemGroup({ dfmVerdict: 'warn', dfmScore: 80 })).toBe('ready');
    });

    it('surcharge verdict is ready', () => {
      expect(getProjectItemGroup({ dfmVerdict: 'surcharge', dfmScore: 75 })).toBe('ready');
    });

    it('consult verdict is review', () => {
      expect(getProjectItemGroup({ dfmVerdict: 'consult', dfmScore: 95 })).toBe('review');
    });

    it('block verdict is review', () => {
      expect(getProjectItemGroup({ dfmVerdict: 'block', dfmScore: 20 })).toBe('review');
    });
  });
});

describe('Mixed project page: part lines and one Continue (#343)', () => {
  const projectId = 'mixed-proj-1';
  let requestItemHelpSpy: ReturnType<typeof vi.fn>;
  let syncToBackendSpy: ReturnType<typeof vi.fn>;

  const ready = () => makeMockItem({ id: 'ready-1', name: 'Bracket.stl', quoteLineId: 'ql-ready-1', totalPrice: 200, dfmVerdict: 'pass', dfmScore: 95 });
  const review = () => makeMockItem({
    id: 'review-1', name: 'Impeller.stl', quoteLineId: 'ql-review-1', totalPrice: 300, dfmVerdict: 'consult', dfmScore: 65,
    dfm: { thin_wall: { thin_wall_percentage: 8.5 } },
  });

  const setItems = (items: any[]) =>
    useCustomerJobStore.setState({
      currentJob: { id: projectId, status: 'configuring', items: items as any, createdAt: new Date(), updatedAt: new Date() },
    });

  const confirmContinue = async () => {
    fireEvent.click(screen.getByRole('button', { name: /^(continue|continue to checkout|send to an engineer)$/i }));
    fireEvent.click(await screen.findByRole('button', { name: /^confirm$/i }));
  };

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    requestItemHelpSpy = vi.fn().mockResolvedValue({ id: projectId, status: 'needs_help' });
    syncToBackendSpy = vi.fn().mockResolvedValue(true);
    useCustomerAuthStore.setState({ user: { id: 'cust-1', email: 'customer@example.com' } as any });
    useProjectStore.setState({
      activeSessionProjectId: projectId,
      projects: [{ id: projectId, backendId: projectId, accessToken: 'proj-token-xyz', name: 'Mixed Batch Project', status: 'configuring', items: [], totalPrice: 500 } as any],
      requestItemHelp: requestItemHelpSpy,
      syncToBackend: syncToBackendSpy,
    });
  });

  describe('review before payment (decided 2026-10-14)', () => {
    afterEach(() => {
      (globalThis as any).__reviewBeforePayment = false;
    });

    it('one submission: ready, flagged and unpriced parts all go to our engineers in one order', async () => {
      (globalThis as any).__reviewBeforePayment = true;
      const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
        ok: true, status: 200, json: async () => ({ orderId: 'ord-review', orderNumber: 'ORD-REVIEW' }),
      } as any);
      const croc = { ...makeMockItem({ id: 'croc-1', name: 'Croc.stl' }), config: { ...makeMockItem({ id: 'x', name: 'x' }).config, reviewReason: 'This mesh is not watertight and has 309,223 triangles.' } };
      setItems([ready(), review(), croc]);
      render(<CustomerHomePage />);

      fireEvent.click(screen.getByRole('button', { name: /^submit for review$/i }));
      // A priced part keeps its price; only the flagged ones get an engineer's price.
      const summary = await screen.findByTestId('review-summary');
      expect(summary).toHaveTextContent(/1 part priced .*that price stays/);
      expect(summary).toHaveTextContent("2 parts need an engineer's price");
      expect(screen.queryByText(/All 3 parts are checked by hand/)).not.toBeInTheDocument();
      expect(screen.getByText(/You pay only after you accept the quote/)).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: /^confirm$/i }));

      await waitFor(() => expect(fetchSpy).toHaveBeenCalledTimes(1));
      const [url, options] = fetchSpy.mock.calls[0];
      expect(String(url)).toContain('/api/customers/confirm-order');
      const body = JSON.parse(options?.body as string);
      expect(body.items.map((i: any) => i.quoteLineId)).toEqual(['ql-ready-1', 'ql-review-1']);
      expect(body.reviewItems).toHaveLength(1);
      expect(body.reviewItems[0]).toMatchObject({ fileName: 'Croc.stl', quantity: 1 });
      expect(body.reviewItems[0].reason).toMatch(/Couldn't be priced automatically/);
      // No separate help request: it's all one order now.
      expect(requestItemHelpSpy).not.toHaveBeenCalled();
      await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith('/checkout?orderId=ord-review'));
    });
  });

  it('shows priced parts as part lines with no per-part Continue or Get Help', () => {
    setItems([ready(), review()]);
    render(<CustomerHomePage />);

    expect(screen.getByText('Ready to Order')).toBeInTheDocument();
    expect(screen.getByText('Needs manual review')).toBeInTheDocument();
    expect(screen.getByTestId('part-line-ready-1')).toBeInTheDocument();
    expect(screen.getByTestId('part-line-review-1')).toBeInTheDocument();
    expect(screen.getByText(/Thin walls detected/)).toBeInTheDocument();
    // Collapsed: no full cards, so none of their buttons.
    expect(screen.queryByTestId('btn-confirm-ready-1')).not.toBeInTheDocument();
    expect(screen.queryByTestId('btn-help-review-1')).not.toBeInTheDocument();
    expect(screen.getByTestId('continue-summary')).toHaveTextContent(/1 ready · ₹200/);
    expect(screen.getByTestId('continue-summary')).toHaveTextContent(/1 for engineering review/);
    expect(screen.getByRole('button', { name: /^continue$/i })).toBeEnabled();
  });

  it('one Continue: flagged parts go to engineers, then ready parts go to checkout', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
      ok: true, status: 200, json: async () => ({ orderId: 'ord-ready-only', orderNumber: 'ORD-READY' }),
    } as any);
    setItems([ready(), review()]);
    render(<CustomerHomePage />);

    await confirmContinue();

    await waitFor(() => expect(requestItemHelpSpy).toHaveBeenCalledWith(projectId, 'review-1'));
    expect(syncToBackendSpy).toHaveBeenCalledWith(projectId);
    await waitFor(() => expect(fetchSpy).toHaveBeenCalledTimes(1));
    const [url, options] = fetchSpy.mock.calls[0];
    expect(String(url)).toContain('/api/customers/confirm-order');
    const body = JSON.parse(options?.body as string);
    expect(body.items.map((i: any) => i.quoteLineId)).toEqual(['ql-ready-1']); // never the flagged part
    await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith('/checkout?orderId=ord-ready-only'));
  });

  it('all flagged: "Send to an engineer" creates no order and no checkout', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    setItems([review()]);
    render(<CustomerHomePage />);

    await confirmContinue();

    await waitFor(() => expect(requestItemHelpSpy).toHaveBeenCalledWith(projectId, 'review-1'));
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(mockNavigate).not.toHaveBeenCalled();
  });

  it('all ready: the button reads "Continue to checkout"', () => {
    setItems([ready()]);
    render(<CustomerHomePage />);
    expect(screen.getByRole('button', { name: /^continue to checkout$/i })).toBeEnabled();
  });

  it('an unticked part is left out of the round', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    setItems([ready(), review()]);
    render(<CustomerHomePage />);

    fireEvent.click(screen.getByRole('checkbox', { name: /include bracket/i }));
    expect(screen.getByRole('button', { name: /^send to an engineer$/i })).toBeEnabled();
    await confirmContinue();

    await waitFor(() => expect(requestItemHelpSpy).toHaveBeenCalledTimes(1));
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('Continue waits until every part is priced', () => {
    const unpriced = makeMockItem({ id: 'pending-1', name: 'Pending.stl' });
    setItems([ready(), unpriced]);
    render(<CustomerHomePage />);
    expect(screen.getByTestId('continue-summary')).toHaveTextContent(/Finish configuring 1 part to continue/);
    expect(screen.getByRole('button', { name: /^continue to checkout$/i })).toBeDisabled();
  });

  it('a part already with our team is shown as such and not sent again', () => {
    const r = review();
    const helped = { ...r, config: { ...r.config, helpRequested: true } };
    setItems([ready(), helped]);
    render(<CustomerHomePage />);

    expect(screen.getByText('With our team')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^continue to checkout$/i })).toBeEnabled();
  });

  it('a part the slicer refuses no longer blocks Continue: it goes to engineers', async () => {
    const unpriced = makeMockItem({ id: 'croc-1', name: 'Croc.stl' });
    setItems([ready(), unpriced]);
    render(<CustomerHomePage />);

    expect(screen.getByRole('button', { name: /^continue to checkout$/i })).toBeDisabled();
    fireEvent.click(screen.getByTestId('btn-fail-price-croc-1')); // Calculate refused (422)

    expect(await screen.findByTestId('part-line-croc-1')).toBeInTheDocument();
    expect(screen.getByText(/Couldn't be priced automatically: the mesh has gaps/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^continue$/i })).toBeEnabled();

    await confirmContinue();
    await waitFor(() => expect(requestItemHelpSpy).toHaveBeenCalledWith(projectId, 'croc-1'));
  });

  it('edit opens the full card in place and "Done editing" collapses it', () => {
    setItems([ready()]);
    render(<CustomerHomePage />);

    fireEvent.click(screen.getByRole('button', { name: /edit bracket/i }));
    expect(screen.getByTestId('inline-part-card-ready-1')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /done editing/i }));
    expect(screen.queryByTestId('inline-part-card-ready-1')).not.toBeInTheDocument();
    expect(screen.getByTestId('part-line-ready-1')).toBeInTheDocument();
  });

  it('a part being edited stays in place; once closed with a stale price it needs configuring again (#343)', () => {
    const readyItem = ready();
    setItems([readyItem]);
    const { rerender } = render(<CustomerHomePage />);
    fireEvent.click(screen.getByRole('button', { name: /edit bracket/i }));

    // A change made its price stale (the store drops pricing on any price-input change).
    const stale = { ...readyItem, pricing: undefined, previousTotalPrice: 200 };
    setItems([stale]);
    rerender(<CustomerHomePage />);

    // Open for editing: it doesn't jump away under the cursor...
    expect(screen.getByText('Ready to Order')).toBeInTheDocument();
    expect(screen.getByTestId('inline-part-card-ready-1')).toBeInTheDocument();
    // ...but it can't be ordered at its old price.
    expect(screen.getByRole('button', { name: /^continue/i })).toBeDisabled();
    expect(screen.getByText('Finish configuring 1 part to continue.')).toBeInTheDocument();

    // Done editing without recalculating: it moves to "Still configuring".
    fireEvent.click(screen.getByRole('button', { name: /done editing/i }));
    expect(screen.queryByText('Ready to Order')).not.toBeInTheDocument();
    expect(screen.getByText('Still configuring')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^continue/i })).toBeDisabled();
  });
});
