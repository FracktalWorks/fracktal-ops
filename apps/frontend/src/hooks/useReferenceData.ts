import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  fetchMaterialsApi,
  fetchMachinesApi,
  fetchProcessesApi,
  fetchInfillOptionsApi,
  fetchPrecisionLevelsApi,
  fetchMachineMaterialsApi,
} from '@/lib/api';
import { useStaffAuthStore } from '@/store/authStore';
import type { MaterialOption, InfillOption, PrecisionOption } from '@/types/customer';
import type { MachineOption, ProcessOption, MachineMaterial } from '@/types/internal';

// ── Query Keys ─────────────────────────────────────────────────────────────
export const QUERY_KEYS = {
  materials: ['referenceData', 'materials'] as const,
  machines: ['referenceData', 'machines'] as const,
  processes: ['referenceData', 'processes'] as const,
  infillOptions: ['referenceData', 'infillOptions'] as const,
  precisionOptions: ['referenceData', 'precisionOptions'] as const,
  machineMaterials: ['referenceData', 'machineMaterials'] as const,
};

const DEFAULT_STALE_TIME = 5 * 60 * 1000; // 5 minutes

// React Query's default retry (3x, exponential backoff) is meant for
// transient failures (network blips, a 500) -- it makes no sense for a 403,
// which will never succeed no matter how many times it's retried. Confirmed
// live in production 2026-09-07: a customer session with a stale cached
// staff role (see useMachinesQuery/useProcessesQuery's isStaff check below)
// produced 4 retries each for both queries within ~10 seconds, real traffic
// hitting the backend for a request that was permission-denied from the
// first attempt. Caps the pointless-retry cost regardless of whether/when
// the deeper root cause (the stale role check itself) gets fixed.
function retryUnlessForbidden(failureCount: number, error: any): boolean {
  const status = error?.response?.status;
  if (status === 403 || status === 401) return false;
  return failureCount < 3;
}

// Shared, module-level fallback -- `query.data || []` would otherwise
// create a brand-new array literal on every single render for as long as
// `.data` stays undefined (loading, or a query that errors/never
// resolves). Any effect with one of useAllReferenceData()'s return values
// in its dependency array (e.g. CustomerHomePage.tsx's project-sync
// effect, which depends on `materials`) then sees a "changed" dependency
// on every render even though nothing real changed, refires, and if that
// effect's own body triggers a re-render (it does -- it writes to a
// zustand store CustomerHomePage also subscribes to), the cycle repeats
// with no natural end until the query actually resolves. A single shared
// reference makes the fallback referentially stable across renders so
// dependent effects only refire when the data genuinely changes.
const EMPTY_ARRAY: never[] = [];

// ── Materials Hook ─────────────────────────────────────────────────────────
export function useMaterialsQuery() {
  return useQuery({
    queryKey: QUERY_KEYS.materials,
    queryFn: async () => {
      const data = await fetchMaterialsApi();
      if (!data || !Array.isArray(data.materials)) return [];
      return data.materials.map((m: any): MaterialOption => ({
        id: m.id,
        name: m.name,
        colors: m.colors || [],
        pricePerGram: m.pricePerGram,
        description: m.description || undefined,
        density: m.density || undefined,
        family: m.family || 'fdm',
        isActive: typeof m.isActive === 'boolean' ? m.isActive : undefined,
        marginPercent: m.marginPercent ?? undefined,
        pricePerArea: m.pricePerArea ?? undefined,
        startupCostBase: m.startupCostBase ?? undefined,
        machineCostPerHour: m.machineCostPerHour ?? undefined,
        slicerMaterialKey: m.slicerMaterialKey ?? undefined,
      }));
    },
    staleTime: DEFAULT_STALE_TIME,
  });
}

// ── Machines Hook ──────────────────────────────────────────────────────────
// Staff-only, like useMachineMaterialsQuery below -- machines.py's GET /
// is require_role(["internal","admin"]) with no public equivalent
// (deliberate: it would otherwise leak every machine's costPerHour to
// anyone). Customers never pick a printer anyway (auto-selected
// server-side during pricing), so gating this to staff callers costs
// nothing on the customer side and avoids a 401 poisoning
// useAllReferenceData()'s aggregate isError for every anonymous session.
// Found live 2026-08-27 alongside the fetchMaterialsApi fix in api.ts.
export function useMachinesQuery() {
  const user = useStaffAuthStore((state) => state.user);
  const isStaff = user?.role === 'admin' || user?.role === 'internal';
  const isStaffRoute = /^\/(dashboard|internal|admin)(\/|$)/.test(window.location.pathname);

  return useQuery({
    queryKey: QUERY_KEYS.machines,
    queryFn: async () => {
      const data = await fetchMachinesApi();
      if (!data || !Array.isArray(data.machines)) return [];
      return data.machines.map((m: any): MachineOption => ({
        id: m.id,
        name: m.name,
        model: m.model,
        buildVolume: [m.buildVolumeX || 0, m.buildVolumeY || 0, m.buildVolumeZ || 0] as [number, number, number],
        nozzleDiameter: m.nozzleSizeMm || 0,
        costPerHour: m.costPerHour || 0,
        family: m.family || 'fdm',
        processId: m.processId,
        isAvailable: m.isAvailable ?? true,
        // Previously missing from this mapper (found migrating InternalMachines.tsx
        // off adminStore.ts, which does map these) — without them, an edit
        // modal prefilled from this hook's data would silently blank out an
        // existing machine's slicer/thermal config on every save.
        slicerPrinterId: m.slicerPrinterId ?? undefined,
        qualityDirName: m.qualityDirName ?? undefined,
        heatedChamber: m.heatedChamber ?? undefined,
        maxNozzleTempC: m.maxNozzleTempC ?? undefined,
      }));
    },
    enabled: isStaff && isStaffRoute,
    staleTime: DEFAULT_STALE_TIME,
    retry: retryUnlessForbidden,
  });
}

// ── Processes Hook ─────────────────────────────────────────────────────────
// Staff-only, same reasoning as useMachinesQuery above -- processes.py's
// GET / is also require_role(["internal","admin"]) with no public
// equivalent, and no customer-facing component actually reads this data
// (confirmed: InlinePartCard.tsx destructures a `processes` prop but never
// references it). Found live 2026-08-27.
export function useProcessesQuery() {
  const user = useStaffAuthStore((state) => state.user);
  const isStaff = user?.role === 'admin' || user?.role === 'internal';
  const isStaffRoute = /^\/(dashboard|internal|admin)(\/|$)/.test(window.location.pathname);

  return useQuery({
    queryKey: QUERY_KEYS.processes,
    queryFn: async () => {
      const data = await fetchProcessesApi();
      if (!data || !Array.isArray(data.processes)) return [];
      return data.processes.map((pr: any): ProcessOption => ({
        id: pr.id,
        name: pr.name,
        description: pr.description || undefined,
        family: pr.family || 'fdm',
        baseMultiplier: pr.multiplier || 1.0,
        isActive: pr.isActive ?? true,
      }));
    },
    enabled: isStaff && isStaffRoute,
    staleTime: DEFAULT_STALE_TIME,
    retry: retryUnlessForbidden,
  });
}

// ── Infill Options Hook ───────────────────────────────────────────────────
export function useInfillOptionsQuery() {
  return useQuery({
    queryKey: QUERY_KEYS.infillOptions,
    queryFn: async () => {
      const data = await fetchInfillOptionsApi();
      if (!data || !Array.isArray(data.infillOptions)) return [];
      return data.infillOptions.map((o: any): InfillOption => ({
        id: o.id,
        name: o.label,
        percent: o.percent,
        description: o.description || undefined,
      }));
    },
    staleTime: DEFAULT_STALE_TIME,
  });
}

// ── Precision Levels Hook ─────────────────────────────────────────────────
export function usePrecisionOptionsQuery() {
  return useQuery({
    queryKey: QUERY_KEYS.precisionOptions,
    queryFn: async () => {
      const data = await fetchPrecisionLevelsApi();
      if (!data || !Array.isArray(data.precisionLevels)) return [];
      return data.precisionLevels.map((o: any): PrecisionOption => ({
        id: o.id,
        name: o.label,
        layerHeight: o.layerHeightMm,
        description: o.description || undefined,
      }));
    },
    staleTime: DEFAULT_STALE_TIME,
  });
}

// ── Machine Materials Overrides Hook (Staff Only) ─────────────────────────
// Fixed 2026-09-12 (found while verifying internal access before a page
// rename): this was `enabled: isAdmin && isStaffRoute` -- admin-only --
// while the route guard (App.tsx's ProtectedRoute on /dashboard/
// machine-materials), the nav config (navigation.ts's 'Overrides' item),
// and the backend (require_role(["internal","admin"]) on this endpoint)
// all already agreed internal should have full access. useMachinesQuery's
// own comment above even says "Staff-only, like useMachineMaterialsQuery
// below" -- the two hooks' comments contradicted each other, a real sign
// this was a copy/refactor slip, not a deliberate restriction. Net effect
// before this fix: an internal user could navigate to the page and see it
// render, but the query never fired for them, so the table silently
// showed empty forever -- no error, no loading state, just wrong data.
export function useMachineMaterialsQuery() {
  const user = useStaffAuthStore((state) => state.user);
  const isStaff = user?.role === 'admin' || user?.role === 'internal';
  const isStaffRoute = /^\/(dashboard|internal|admin)(\/|$)/.test(window.location.pathname);

  return useQuery({
    queryKey: QUERY_KEYS.machineMaterials,
    queryFn: async () => {
      const data = await fetchMachineMaterialsApi();
      if (!data || !Array.isArray(data.machineMaterials)) return [];
      return data.machineMaterials as MachineMaterial[];
    },
    enabled: isStaff && isStaffRoute,
    staleTime: DEFAULT_STALE_TIME,
    retry: retryUnlessForbidden,
  });
}

// ── Composite Hook for All Reference Data ────────────────────────────────
export function useAllReferenceData() {
  const materialsQuery = useMaterialsQuery();
  const machinesQuery = useMachinesQuery();
  const processesQuery = useProcessesQuery();
  const infillOptionsQuery = useInfillOptionsQuery();
  const precisionOptionsQuery = usePrecisionOptionsQuery();
  const machineMaterialsQuery = useMachineMaterialsQuery();

  const isLoading =
    materialsQuery.isLoading ||
    machinesQuery.isLoading ||
    processesQuery.isLoading ||
    infillOptionsQuery.isLoading ||
    precisionOptionsQuery.isLoading;

  const isError =
    materialsQuery.isError ||
    machinesQuery.isError ||
    processesQuery.isError ||
    infillOptionsQuery.isError ||
    precisionOptionsQuery.isError;

  return {
    materials: materialsQuery.data || EMPTY_ARRAY,
    machines: machinesQuery.data || EMPTY_ARRAY,
    processes: processesQuery.data || EMPTY_ARRAY,
    infillOptions: infillOptionsQuery.data || EMPTY_ARRAY,
    precisionOptions: precisionOptionsQuery.data || EMPTY_ARRAY,
    machineMaterials: machineMaterialsQuery.data || EMPTY_ARRAY,
    isLoading,
    isError,
    refetchAll: async () => {
      await Promise.all([
        materialsQuery.refetch(),
        machinesQuery.refetch(),
        processesQuery.refetch(),
        infillOptionsQuery.refetch(),
        precisionOptionsQuery.refetch(),
        machineMaterialsQuery.refetch(),
      ]);
    },
  };
}

// ── Invalidation Helper Hook ──────────────────────────────────────────────
export function useInvalidateReferenceData() {
  const queryClient = useQueryClient();

  return {
    invalidateMaterials: () => queryClient.invalidateQueries({ queryKey: QUERY_KEYS.materials }),
    invalidateMachines: () => queryClient.invalidateQueries({ queryKey: QUERY_KEYS.machines }),
    invalidateProcesses: () => queryClient.invalidateQueries({ queryKey: QUERY_KEYS.processes }),
    invalidateInfill: () => queryClient.invalidateQueries({ queryKey: QUERY_KEYS.infillOptions }),
    invalidatePrecision: () => queryClient.invalidateQueries({ queryKey: QUERY_KEYS.precisionOptions }),
    invalidateMachineMaterials: () => queryClient.invalidateQueries({ queryKey: QUERY_KEYS.machineMaterials }),
    invalidateAll: () => queryClient.invalidateQueries({ queryKey: ['referenceData'] }),
  };
}
