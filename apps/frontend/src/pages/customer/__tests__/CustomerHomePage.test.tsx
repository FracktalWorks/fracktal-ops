import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import axios from 'axios';
import CustomerHomePage from '../CustomerHomePage';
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

  it('sends exactly 1 POST to /api/customers/confirm-order with items length 1, correct quoteLineId, and createNewOrder: true', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        id: 'ord-101',
        orderId: 'ord-101',
        orderNumber: 'ORD-101',
      }),
    } as any);

    render(<CustomerHomePage />);

    const confirmBtn1 = screen.getByTestId('btn-confirm-item-1');
    expect(confirmBtn1).toBeInTheDocument();

    fireEvent.click(confirmBtn1);

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledTimes(1);
    });

    const [calledUrl, calledOptions] = fetchSpy.mock.calls[0];
    expect(calledUrl).toContain('/api/customers/confirm-order');
    expect(calledOptions?.method).toBe('POST');

    const body = JSON.parse(calledOptions?.body as string);
    expect(body.createNewOrder).toBe(true);
    expect(body.items).toHaveLength(1);
    expect(body.items[0]).toEqual({
      quoteLineId: 'ql-item-1',
      quantity: 1,
    });

    await waitFor(() => {
      expect(mockNavigate).toHaveBeenCalledWith('/checkout?orderId=ord-101');
    });
  });

  it('rapid triple-click on the Confirm button still sends exactly 1 request', async () => {
    // Delay resolution slightly to ensure any unblocked subsequent clicks would overlap
    let resolveResponse: (val: any) => void;
    const pendingPromise = new Promise((resolve) => {
      resolveResponse = resolve;
    });

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementationOnce(() => pendingPromise as any);

    render(<CustomerHomePage />);

    const confirmBtn1 = screen.getByTestId('btn-confirm-item-1');

    // Fire 3 clicks rapidly
    fireEvent.click(confirmBtn1);
    fireEvent.click(confirmBtn1);
    fireEvent.click(confirmBtn1);

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledTimes(1);
    });

    // Complete the in-flight request
    resolveResponse!({
      ok: true,
      status: 200,
      json: async () => ({
        id: 'ord-101',
        orderId: 'ord-101',
        orderNumber: 'ORD-101',
      }),
    });

    await waitFor(() => {
      expect(mockNavigate).toHaveBeenCalledWith('/checkout?orderId=ord-101');
    });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });

  it('confirming two different parts sends two separate single-item requests with different quoteLineIds', async () => {
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          id: 'ord-item-1',
          orderId: 'ord-item-1',
          orderNumber: 'ORD-101',
        }),
      } as any)
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          id: 'ord-item-2',
          orderId: 'ord-item-2',
          orderNumber: 'ORD-102',
        }),
      } as any);

    render(<CustomerHomePage />);

    // Confirm Part 1
    const confirmBtn1 = screen.getByTestId('btn-confirm-item-1');
    fireEvent.click(confirmBtn1);

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledTimes(1);
    });

    const body1 = JSON.parse(fetchSpy.mock.calls[0][1]?.body as string);
    expect(body1.createNewOrder).toBe(true);
    expect(body1.items).toHaveLength(1);
    expect(body1.items[0].quoteLineId).toBe('ql-item-1');

    // Confirm Part 2
    const confirmBtn2 = screen.getByTestId('btn-confirm-item-2');
    fireEvent.click(confirmBtn2);

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledTimes(2);
    });

    const body2 = JSON.parse(fetchSpy.mock.calls[1][1]?.body as string);
    expect(body2.createNewOrder).toBe(true);
    expect(body2.items).toHaveLength(1);
    expect(body2.items[0].quoteLineId).toBe('ql-item-2');
  });
});

describe('CustomerHomePage — split-dialog "Wait for Internal Response" actually submits (issue found 2026-09-17)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();

    const projectId = 'proj-session-2';

    useCustomerAuthStore.setState({
      user: { id: 'cust-user-1', email: 'user@example.com' } as any,
    });

    useProjectStore.setState({
      activeSessionProjectId: null,
      projects: [],
    });

    useCustomerJobStore.setState({
      currentJob: {
        id: projectId,
        status: 'configuring',
        items: [
          // dfmVerdict-blocked, not score-blocked -- a low file.dfm.printability_score
          // would also disable the "Get Quote for Entire Project" button itself
          // (a separate, pre-existing issue, not this test's concern).
          { ...makeMockJobItem('item-help', 'ql-help', 'blocked-part.stl'), pricing: { quoteLineId: 'ql-help', totalPrice: 200, dfmVerdict: 'block' } } as any,
          makeMockJobItem('item-ready', 'ql-ready', 'ready-part.stl') as any,
        ],
        createdAt: new Date(),
        updatedAt: new Date(),
      },
    });
  });

  it('creates and syncs a needs_help project for the blocked item when "Wait for Internal Response" is clicked', async () => {
    const postSpy = vi.spyOn(axios, 'post').mockResolvedValue({ data: { project: { id: 'backend-proj-1' } } } as any);

    render(<CustomerHomePage />);

    fireEvent.click(screen.getByText('Get Quote for Entire Project'));

    // Split dialog should appear, showing the blocked part as pending help
    // and the other part as ready.
    expect(await screen.findByText(/Awaiting Internal Team Response \(1\)/)).toBeInTheDocument();
    expect(screen.getByText(/Ready to Quote & Order \(1\)/)).toBeInTheDocument();

    fireEvent.click(screen.getByText('Wait for Internal Response'));

    // Before the fix, nothing called the backend at all here -- the dialog
    // just closed with the customer believing internal had been notified.
    await waitFor(() => {
      expect(postSpy).toHaveBeenCalledWith(
        expect.stringContaining('/projects/'),
        expect.objectContaining({
          status: 'needs_help',
          items: expect.arrayContaining([
            expect.objectContaining({ fileName: 'blocked-part' }),
          ]),
        })
      );
    });

    // Dialog closes once the submission completes.
    await waitFor(() => {
      expect(screen.queryByText('Wait for Internal Response')).not.toBeInTheDocument();
    });
  });
});
