import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import {
  useMaterialsQuery,
  useMachinesQuery,
  useProcessesQuery,
  useInfillOptionsQuery,
  usePrecisionOptionsQuery,
  useAllReferenceData,
  QUERY_KEYS,
} from '../useReferenceData';
import * as apiModule from '@/lib/api';
import { useStaffAuthStore } from '@/store/authStore';

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual('@/lib/api');
  return {
    ...actual,
    fetchMaterialsApi: vi.fn(),
    fetchMachinesApi: vi.fn(),
    fetchProcessesApi: vi.fn(),
    fetchInfillOptionsApi: vi.fn(),
    fetchPrecisionLevelsApi: vi.fn(),
    fetchMachineMaterialsApi: vi.fn(),
  };
});

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
      },
    },
  });
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
}

describe('useReferenceData React Query Hooks', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Object.defineProperty(window, 'location', {
      value: { pathname: '/dashboard/test' },
      writable: true,
    });
  });

  afterEach(() => {
    // useMachinesQuery/useProcessesQuery are staff-gated (enabled: isStaff)
    // -- reset between tests so a staff session set for one test doesn't
    // leak into the next.
    useStaffAuthStore.setState({ token: null, user: null, isAuthenticated: false });
  });

  it('fetches and maps materials query correctly', async () => {
    vi.mocked(apiModule.fetchMaterialsApi).mockResolvedValueOnce({
      materials: [
        {
          id: 'mat-1',
          name: 'PLA',
          colors: ['Red', 'Black'],
          pricePerGram: 3,
          family: 'fdm',
          density: 1.24,
        },
      ],
    });

    const { result } = renderHook(() => useMaterialsQuery(), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data).toEqual([
      {
        id: 'mat-1',
        name: 'PLA',
        colors: ['Red', 'Black'],
        pricePerGram: 3,
        description: undefined,
        density: 1.24,
        family: 'fdm',
        marginPercent: undefined,
        pricePerArea: undefined,
        startupCostBase: undefined,
        machineCostPerHour: undefined,
        slicerMaterialKey: undefined,
      },
    ]);
  });

  // Staff get inactive materials too; a new staff-quote part must not start
  // on one (Metorite 1559), so the flag is kept.
  it("keeps a material's active flag", async () => {
    vi.mocked(apiModule.fetchMaterialsApi).mockResolvedValueOnce({
      materials: [
        { id: 'mat-1', name: 'PLA', colors: [], pricePerGram: 3, family: 'fdm', isActive: true },
        { id: 'mat-2', name: 'Old PLA', colors: [], pricePerGram: 2, family: 'fdm', isActive: false },
      ],
    });
    const { result } = renderHook(() => useMaterialsQuery(), { wrapper: createWrapper() });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data!.map((m) => m.isActive)).toEqual([true, false]);
  });

  it('fetches and maps machines query correctly', async () => {
    // useMachinesQuery is staff-gated -- machines.py's GET / requires
    // internal/admin (would otherwise leak costPerHour to anyone), so the
    // query never fires without a staff session.
    useStaffAuthStore.setState({
      token: 'test-token',
      user: { id: 'staff-1', name: 'Staff', email: 'staff@fracktal.in', role: 'internal' },
      isAuthenticated: true,
    });
    vi.mocked(apiModule.fetchMachinesApi).mockResolvedValueOnce({
      machines: [
        {
          id: 'mach-1',
          name: 'Julia Basic',
          model: 'Julia 250',
          buildVolumeX: 250,
          buildVolumeY: 250,
          buildVolumeZ: 250,
          nozzleSizeMm: 0.4,
          costPerHour: 100,
          family: 'fdm',
          processId: 'proc-1',
          isAvailable: true,
        },
      ],
    });

    const { result } = renderHook(() => useMachinesQuery(), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data).toEqual([
      {
        id: 'mach-1',
        name: 'Julia Basic',
        model: 'Julia 250',
        buildVolume: [250, 250, 250],
        nozzleDiameter: 0.4,
        costPerHour: 100,
        family: 'fdm',
        processId: 'proc-1',
        isAvailable: true,
      },
    ]);
  });

  it('fetches and maps processes query correctly', async () => {
    // useProcessesQuery is staff-gated for the same reason as machines above.
    useStaffAuthStore.setState({
      token: 'test-token',
      user: { id: 'staff-1', name: 'Staff', email: 'staff@fracktal.in', role: 'internal' },
      isAuthenticated: true,
    });
    vi.mocked(apiModule.fetchProcessesApi).mockResolvedValueOnce({
      processes: [
        {
          id: 'proc-1',
          name: 'FDM 3D Printing',
          family: 'fdm',
          multiplier: 1.2,
          isActive: true,
        },
      ],
    });

    const { result } = renderHook(() => useProcessesQuery(), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data).toEqual([
      {
        id: 'proc-1',
        name: 'FDM 3D Printing',
        description: undefined,
        family: 'fdm',
        baseMultiplier: 1.2,
        isActive: true,
      },
    ]);
  });

  it('fetches and maps infill options query correctly', async () => {
    vi.mocked(apiModule.fetchInfillOptionsApi).mockResolvedValueOnce({
      infillOptions: [
        {
          id: 'inf-20',
          label: '20% Standard Infill',
          percent: 20,
        },
      ],
    });

    const { result } = renderHook(() => useInfillOptionsQuery(), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data).toEqual([
      {
        id: 'inf-20',
        name: '20% Standard Infill',
        percent: 20,
        description: undefined,
      },
    ]);
  });

  it('fetches and maps precision options query correctly', async () => {
    vi.mocked(apiModule.fetchPrecisionLevelsApi).mockResolvedValueOnce({
      precisionLevels: [
        {
          id: 'prec-norm',
          label: 'Normal',
          layerHeightMm: 0.2,
        },
      ],
    });

    const { result } = renderHook(() => usePrecisionOptionsQuery(), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data).toEqual([
      {
        id: 'prec-norm',
        name: 'Normal',
        layerHeight: 0.2,
        description: undefined,
      },
    ]);
  });

  it('combines reference data query results in useAllReferenceData', async () => {
    vi.mocked(apiModule.fetchMaterialsApi).mockResolvedValueOnce({ materials: [{ id: 'm1', name: 'PLA', pricePerGram: 2 }] });
    vi.mocked(apiModule.fetchMachinesApi).mockResolvedValueOnce({ machines: [] });
    vi.mocked(apiModule.fetchProcessesApi).mockResolvedValueOnce({ processes: [] });
    vi.mocked(apiModule.fetchInfillOptionsApi).mockResolvedValueOnce({ infillOptions: [] });
    vi.mocked(apiModule.fetchPrecisionLevelsApi).mockResolvedValueOnce({ precisionLevels: [] });
    vi.mocked(apiModule.fetchMachineMaterialsApi).mockResolvedValueOnce({ machineMaterials: [] });

    const { result } = renderHook(() => useAllReferenceData(), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(result.current.materials).toHaveLength(1);
    expect(result.current.materials[0].name).toBe('PLA');
  });
});
