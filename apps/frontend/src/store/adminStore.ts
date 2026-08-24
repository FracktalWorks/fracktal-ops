import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { MaterialOption, InfillOption, PrecisionOption } from '@/types/customer';
import type { MachineOption, ProcessOption, MachineMaterial } from '@/types/internal';
import axios from 'axios';
import { useStaffAuthStore } from '@/store/authStore';
import { queryClient } from '@/lib/queryClient';
import { QUERY_KEYS } from '@/hooks/useReferenceData';

const API_BASE_URL = import.meta.env.VITE_API_URL;

// Create an axios instance that attaches auth headers. This instance is
// used both for public reference-data reads (materials/machines/etc,
// called from both portals, no auth required by the backend either way)
// and admin CRUD writes (staff-only, only ever called from /dashboard/*
// pages) -- always attaching the staff session's token is correct for
// both cases.
const adminApi = axios.create({ baseURL: API_BASE_URL });
adminApi.interceptors.request.use((config) => {
  const token = useStaffAuthStore.getState().token;
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// Module-level (not per-store-instance) dedup: fetchConfigurations is
// called from both App.tsx's root mount and CustomerHomePage.tsx's own
// mount, which fired 6 GET requests twice in immediate succession on
// every customer home page load. Caching the in-flight/settled promise
// here means every caller within the same SPA session shares one real
// fetch — a full page reload still gets fresh data (the module re-runs).
let configsFetchPromise: Promise<void> | null = null;

// ===========================================
// ADMIN STORE - Configuration management
// ===========================================

interface AdminState {
  // True only once a real fetchConfigurations() network round-trip has
  // resolved this session — NOT the same as materials.length > 0, which
  // the zustand `persist` middleware satisfies immediately on page load
  // from a possibly-stale localStorage snapshot (e.g. from before a
  // material was renamed/edited in another session). Consumers that need
  // to know "is this data actually fresh, not just non-empty" (like
  // CustomerHomePage's project-reconstruction effect, which bakes a
  // materialId into a project permanently) should gate on this instead
  // of materials.length. Found live 2026-08-10.
  configsLoaded: boolean;

  // Fracktal Materials (DB-backed)
  materials: MaterialOption[];

  // Generic Materials (manually entered, local store)
  genericMaterials: MaterialOption[];


  // Infill options
  infillOptions: InfillOption[];


  // Precision options
  precisionOptions: PrecisionOption[];


  // Machines (internal only)
  machines: MachineOption[];


  // Processes (internal only)
  processes: ProcessOption[];


  // Machine Materials (Overrides)
  machineMaterials: MachineMaterial[];


  // Settings
  settings: {
    companyName: string;
    companyEmail: string;
    defaultTaxRate: number;
    defaultMargin: number;
    maxFileSize: number;
    maxFilesPerUpload: number;
    quoteValidityDays: number;
  };
}

interface AdminActions {
  // Fracktal Materials
  addMaterial: (material: MaterialOption) => void;
  updateMaterial: (id: string, updates: Partial<MaterialOption>) => void;
  deleteMaterial: (id: string) => void;

  // Generic Materials
  addGenericMaterial: (material: MaterialOption) => void;
  updateGenericMaterial: (id: string, updates: Partial<MaterialOption>) => void;
  deleteGenericMaterial: (id: string) => void;


  // Infill
  addInfillOption: (option: InfillOption) => void;
  updateInfillOption: (id: string, updates: Partial<InfillOption>) => void;
  deleteInfillOption: (id: string) => void;


  // Precision
  addPrecisionOption: (option: PrecisionOption) => void;
  updatePrecisionOption: (id: string, updates: Partial<PrecisionOption>) => void;
  deletePrecisionOption: (id: string) => void;


  // Machines
  addMachine: (machine: MachineOption) => void;
  updateMachine: (id: string, updates: Partial<MachineOption>) => void;
  deleteMachine: (id: string) => void;


  // Processes
  addProcess: (process: Omit<ProcessOption, 'id'>) => Promise<ProcessOption | null>;
  updateProcess: (id: string, updates: Partial<ProcessOption>) => void;
  deleteProcess: (id: string) => void;


  // Machine Materials
  addMachineMaterial: (mapping: Omit<MachineMaterial, 'id'>) => Promise<void>;
  updateMachineMaterial: (id: string, updates: Partial<MachineMaterial>) => Promise<void>;
  deleteMachineMaterial: (id: string) => Promise<void>;


  // Settings
  updateSettings: (updates: Partial<AdminState['settings']>) => void;

  // Sync Configurations
  fetchConfigurations: () => Promise<void>;
}

export const useAdminStore = create<AdminState & AdminActions>()(
  persist(
    (set) => ({
      // Initial state with defaults
      configsLoaded: false,
      materials: [],
      genericMaterials: [],
      infillOptions: [],
      precisionOptions: [
        { id: 'opt-ultra', name: 'Ultra', layerHeight: 0.1 },
        { id: 'opt-high', name: 'High', layerHeight: 0.15 },
        { id: 'opt-normal', name: 'Normal', layerHeight: 0.2 },
        { id: 'opt-low', name: 'Low', layerHeight: 0.3 },
      ],
      machines: [],
      processes: [],
      machineMaterials: [],
      settings: {
        companyName: 'Fracktal Works',
        companyEmail: 'quotes@fracktal.in',
        defaultTaxRate: 18,
        defaultMargin: 35,
        maxFileSize: 50 * 1000 * 1000, // 50MB (decimal) — display default only, see note below; not read by any real upload enforcement path
        maxFilesPerUpload: 50,
        quoteValidityDays: 30,
      },

      // Materials
      addMaterial: async (material) => {
        try {
          await adminApi.post('/internal/materials/', {
            name: material.name,
            colors: material.colors,
            density: material.density,
            pricePerGram: Math.round(material.pricePerGram),
            description: material.description,
            isActive: true,
            family: material.family,
            marginPercent: material.marginPercent,
            pricePerArea: material.pricePerArea,
            startupCostBase: material.startupCostBase,
            machineCostPerHour: material.machineCostPerHour,
          });
        } catch (err) {
          console.error("Failed to add material in backend:", err);
        }
        set((state) => ({ materials: [...state.materials, material] }));
        queryClient.invalidateQueries({ queryKey: QUERY_KEYS.materials });
      },
      updateMaterial: async (id, updates) => {
        try {
          await adminApi.patch(`/internal/materials/${id}`, {
            name: updates.name,
            colors: updates.colors,
            density: updates.density,
            pricePerGram: updates.pricePerGram !== undefined ? Math.round(updates.pricePerGram) : undefined,
            description: updates.description,
            family: updates.family,
            marginPercent: updates.marginPercent,
            pricePerArea: updates.pricePerArea,
            startupCostBase: updates.startupCostBase,
            machineCostPerHour: updates.machineCostPerHour,
          });
        } catch (err) {
          console.error("Failed to update material in backend:", err);
        }
        set((state) => ({
          materials: state.materials.map((m) =>
            m.id === id ? { ...m, ...updates } : m
          ),
        }));
        queryClient.invalidateQueries({ queryKey: QUERY_KEYS.materials });
      },
      deleteMaterial: async (id) => {
        try {
          await adminApi.delete(`/internal/materials/${id}`);
          set((state) => ({
            materials: state.materials.filter((m) => m.id !== id),
          }));
          queryClient.invalidateQueries({ queryKey: QUERY_KEYS.materials });
        } catch (err) {
          console.error("Failed to delete material in backend:", err);
          throw err;
        }
      },

      // Generic Materials
      addGenericMaterial: (material) =>
        set((state) => ({ genericMaterials: [...state.genericMaterials, material] })),
      updateGenericMaterial: (id, updates) =>
        set((state) => ({
          genericMaterials: state.genericMaterials.map((m) =>
            m.id === id ? { ...m, ...updates } : m
          ),
        })),
      deleteGenericMaterial: (id) =>
        set((state) => ({
          genericMaterials: state.genericMaterials.filter((m) => m.id !== id),
        })),

      // Infill
      addInfillOption: async (option) => {
        try {
          const res = await adminApi.post('/internal/infill/', {
            label: option.name,
            percent: option.percent,
            description: option.description,
            isActive: true,
          });
          // Use ID returned by backend
          const created = res.data.infillOption;
          set((state) => ({
            infillOptions: [...state.infillOptions, {
              id: created.id,
              name: created.label,
              percent: created.percent,
              description: created.description || undefined,
            }],
          }));
          queryClient.invalidateQueries({ queryKey: QUERY_KEYS.infillOptions });
        } catch (err) {
          console.error("Failed to add infill option in backend:", err);
        }
      },
      updateInfillOption: async (id, updates) => {
        try {
          await adminApi.patch(`/internal/infill/${id}`, {
            label: updates.name,
            percent: updates.percent,
            description: updates.description,
          });
        } catch (err) {
          console.error("Failed to update infill option in backend:", err);
        }
        set((state) => ({
          infillOptions: state.infillOptions.map((o) =>
            o.id === id ? { ...o, ...updates } : o
          ),
        }));
        queryClient.invalidateQueries({ queryKey: QUERY_KEYS.infillOptions });
      },
      deleteInfillOption: async (id) => {
        try {
          await adminApi.delete(`/internal/infill/${id}`);
        } catch (err) {
          console.error("Failed to delete infill option in backend:", err);
        }
        set((state) => ({
          infillOptions: state.infillOptions.filter((o) => o.id !== id),
        }));
        queryClient.invalidateQueries({ queryKey: QUERY_KEYS.infillOptions });
      },

      // Precision
      addPrecisionOption: async (option) => {
        try {
          const res = await adminApi.post('/internal/precision/', {
            name: option.name,
            sizeInMm: option.layerHeight,
            description: option.description,
            multiplier: 1.0,
            isActive: true,
          });
          const created = res.data.precisionLevel;
          set((state) => ({
            precisionOptions: [...state.precisionOptions, {
              id: created.id,
              name: created.label,
              layerHeight: created.layerHeightMm,
              description: created.description || undefined,
            }],
          }));
          queryClient.invalidateQueries({ queryKey: QUERY_KEYS.precisionOptions });
        } catch (err) {
          console.error("Failed to add precision option in backend:", err);
        }
      },
      updatePrecisionOption: async (id, updates) => {
        try {
          await adminApi.patch(`/internal/precision/${id}`, {
            name: updates.name,
            sizeInMm: updates.layerHeight,
            description: updates.description,
          });
        } catch (err) {
          console.error("Failed to update precision option in backend:", err);
        }
        set((state) => ({
          precisionOptions: state.precisionOptions.map((o) =>
            o.id === id ? { ...o, ...updates } : o
          ),
        }));
        queryClient.invalidateQueries({ queryKey: QUERY_KEYS.precisionOptions });
      },
      deletePrecisionOption: async (id) => {
        try {
          await adminApi.delete(`/internal/precision/${id}`);
        } catch (err) {
          console.error("Failed to delete precision option in backend:", err);
        }
        set((state) => ({
          precisionOptions: state.precisionOptions.filter((o) => o.id !== id),
        }));
        queryClient.invalidateQueries({ queryKey: QUERY_KEYS.precisionOptions });
      },

      // Machines
      addMachine: async (machine) => {
        try {
          await adminApi.post('/internal/machines/', {
            name: machine.name,
            model: machine.model,
            buildVolumeX: machine.buildVolume[0],
            buildVolumeY: machine.buildVolume[1],
            buildVolumeZ: machine.buildVolume[2],
            nozzleSizeMm: machine.nozzleDiameter,
            costPerHour: machine.costPerHour,
            family: machine.family,
            processId: machine.processId,
            isAvailable: machine.isAvailable,
            slicerPrinterId: machine.slicerPrinterId || undefined,
            qualityDirName: machine.qualityDirName || undefined,
            heatedChamber: machine.heatedChamber ?? false,
            // `||` coerced an admin-entered 0 to undefined on create
            // (found in review 2026-08-17) -- updateMachine forwards the
            // value unmodified and the read path already uses `??`, so a
            // legitimately-entered 0 survived an edit but silently
            // vanished on the initial create, an input-dependent bug.
            maxNozzleTempC: machine.maxNozzleTempC ?? undefined,
          });
        } catch (err) {
          console.error("Failed to add machine in backend:", err);
        }
        set((state) => ({ machines: [...state.machines, machine] }));
        queryClient.invalidateQueries({ queryKey: QUERY_KEYS.machines });
      },
      updateMachine: async (id, updates) => {
        try {
          await adminApi.patch(`/internal/machines/${id}`, {
            name: updates.name,
            model: updates.model,
            buildVolumeX: updates.buildVolume?.[0],
            buildVolumeY: updates.buildVolume?.[1],
            buildVolumeZ: updates.buildVolume?.[2],
            nozzleSizeMm: updates.nozzleDiameter,
            costPerHour: updates.costPerHour,
            family: updates.family,
            processId: updates.processId,
            isAvailable: updates.isAvailable,
            slicerPrinterId: updates.slicerPrinterId,
            qualityDirName: updates.qualityDirName,
            heatedChamber: updates.heatedChamber,
            maxNozzleTempC: updates.maxNozzleTempC,
          });
        } catch (err) {
          console.error("Failed to update machine in backend:", err);
        }
        set((state) => ({
          machines: state.machines.map((m) =>
            m.id === id ? { ...m, ...updates } : m
          ),
        }));
        queryClient.invalidateQueries({ queryKey: QUERY_KEYS.machines });
      },
      deleteMachine: async (id) => {
        try {
          await adminApi.delete(`/internal/machines/${id}`);
        } catch (err) {
          console.error("Failed to delete machine in backend:", err);
        }
        set((state) => ({
          machines: state.machines.filter((m) => m.id !== id),
        }));
        queryClient.invalidateQueries({ queryKey: QUERY_KEYS.machines });
      },

      // Processes
      addProcess: async (process) => {
        // The server generates the real id — use its response row rather
        // than a client-guessed one, or a freshly-added process would be
        // un-editable/un-deletable (404) until the next full page refresh.
        try {
          const res = await adminApi.post('/internal/processes/', {
            name: process.name,
            description: process.description,
            family: process.family,
            multiplier: process.baseMultiplier,
            isActive: process.isActive,
          });
          const pr = res.data.process;
          const created: ProcessOption = {
            id: pr.id,
            name: pr.name,
            description: pr.description || undefined,
            family: pr.family,
            baseMultiplier: pr.multiplier,
            isActive: pr.isActive,
          };
          set((state) => ({ processes: [...state.processes, created] }));
          queryClient.invalidateQueries({ queryKey: QUERY_KEYS.processes });
          return created;
        } catch (err) {
          console.error("Failed to add process in backend:", err);
          return null;
        }
      },
      updateProcess: async (id, updates) => {
        try {
          await adminApi.patch(`/internal/processes/${id}`, {
            name: updates.name,
            description: updates.description,
            family: updates.family,
            multiplier: updates.baseMultiplier,
            isActive: updates.isActive,
          });
        } catch (err) {
          console.error("Failed to update process in backend:", err);
        }
        set((state) => ({
          processes: state.processes.map((p) =>
            p.id === id ? { ...p, ...updates } : p
          ),
        }));
        queryClient.invalidateQueries({ queryKey: QUERY_KEYS.processes });
      },
      deleteProcess: async (id) => {
        try {
          await adminApi.delete(`/internal/processes/${id}`);
        } catch (err) {
          console.error("Failed to delete process in backend:", err);
        }
        set((state) => ({
          processes: state.processes.filter((p) => p.id !== id),
        }));
        queryClient.invalidateQueries({ queryKey: QUERY_KEYS.processes });
      },

      // Machine Materials
      addMachineMaterial: async (mapping) => {
        try {
          const res = await adminApi.post(`${API_BASE_URL}/internal/machine-materials/`, {
            machineId: mapping.machineId,
            materialId: mapping.materialId,
            costPerHourOverride: mapping.costPerHourOverride,
          });
          const created = res.data.machineMaterial;
          set((state) => ({ machineMaterials: [...state.machineMaterials, created] }));
          queryClient.invalidateQueries({ queryKey: QUERY_KEYS.machineMaterials });
        } catch (err) {
          console.error("Failed to add machine material in backend:", err);
          throw err;
        }
      },
      updateMachineMaterial: async (id, updates) => {
        try {
          await adminApi.patch(`${API_BASE_URL}/internal/machine-materials/${id}`, {
            costPerHourOverride: updates.costPerHourOverride,
            isActive: updates.isActive,
          });
          set((state) => ({
            machineMaterials: state.machineMaterials.map((m) =>
              m.id === id ? { ...m, ...updates } : m
            ),
          }));
          queryClient.invalidateQueries({ queryKey: QUERY_KEYS.machineMaterials });
        } catch (err) {
          console.error("Failed to update machine material in backend:", err);
          throw err;
        }
      },
      deleteMachineMaterial: async (id) => {
        try {
          await adminApi.delete(`${API_BASE_URL}/internal/machine-materials/${id}`);
          set((state) => ({
            machineMaterials: state.machineMaterials.filter((m) => m.id !== id),
          }));
          queryClient.invalidateQueries({ queryKey: QUERY_KEYS.machineMaterials });
        } catch (err) {
          console.error("Failed to delete machine material in backend:", err);
          throw err;
        }
      },

      // Settings
      updateSettings: (updates) =>
        set((state) => ({
          settings: { ...state.settings, ...updates },
        })),

      // Sync Configurations
      fetchConfigurations: async () => {
        if (configsFetchPromise) return configsFetchPromise;
        configsFetchPromise = (async () => {
          // 1. Fetch Materials
          try {
            const res = await adminApi.get(`${API_BASE_URL}/admin/materials/`);
            if (res.data && Array.isArray(res.data.materials) && res.data.materials.length > 0) {
              const mapped = res.data.materials.map((m: any) => ({
                id: m.id,
                name: m.name,
                colors: m.colors || [],
                pricePerGram: m.pricePerGram,
                description: m.description || undefined,
                density: m.density || undefined,
                family: m.family || 'fdm',
                marginPercent: m.marginPercent ?? undefined,
                pricePerArea: m.pricePerArea ?? undefined,
                startupCostBase: m.startupCostBase ?? undefined,
                machineCostPerHour: m.machineCostPerHour ?? undefined,
                // The real apps/slicer-service/apps/dfm material key (e.g.
                // "cf-nylon") — without this, every real caller fell back to
                // sending the display name instead, which silently resolves
                // to PLA physics for any material whose name doesn't happen
                // to match its key. Found live 2026-08-07.
                slicerMaterialKey: m.slicerMaterialKey ?? undefined,
              }));
              set({ materials: mapped });
            }
          } catch (err) {
            console.error("Failed to fetch materials from backend:", err);
          }
          // 1. Fetch Materials
          try {
            const userRole = useStaffAuthStore.getState().user?.role;
            const isStaff = userRole === 'admin' || userRole === 'internal';
            const endpoint = isStaff ? `${API_BASE_URL}/admin/materials/` : `${API_BASE_URL}/materials/`;
            const res = await adminApi.get(endpoint);
            if (res.data && Array.isArray(res.data.materials) && res.data.materials.length > 0) {
              const mapped = res.data.materials.map((m: any) => ({
                id: m.id,
                name: m.name,
                colors: m.colors || [],
                pricePerGram: m.pricePerGram,
                description: m.description || undefined,
                density: m.density || undefined,
                family: m.family || 'fdm',
                marginPercent: m.marginPercent ?? undefined,
                pricePerArea: m.pricePerArea ?? undefined,
                startupCostBase: m.startupCostBase ?? undefined,
                machineCostPerHour: m.machineCostPerHour ?? undefined,
                // The real apps/slicer-service/apps/dfm material key (e.g.
                // "cf-nylon") — without this, every real caller fell back to
                // sending the display name instead, which silently resolves
                // to PLA physics for any material whose name doesn't happen
                // to match its key. Found live 2026-08-07.
                slicerMaterialKey: m.slicerMaterialKey ?? undefined,
              }));
              set({ materials: mapped });
            }
          } catch (err) {
            console.error("Failed to fetch materials from backend:", err);
          }

          // 2. Fetch Machines
          try {
            const res = await adminApi.get(`${API_BASE_URL}/admin/machines/`);
            if (res.data && Array.isArray(res.data.machines) && res.data.machines.length > 0) {
              const mapped = res.data.machines.map((m: any) => ({
                id: m.id,
                name: m.name,
                model: m.model,
                buildVolume: [m.buildVolumeX || 0, m.buildVolumeY || 0, m.buildVolumeZ || 0] as [number, number, number],
                nozzleDiameter: m.nozzleSizeMm || 0,
                costPerHour: m.costPerHour || 0,
                family: m.family || 'fdm',
                processId: m.processId,
                isAvailable: m.isAvailable ?? true,
                slicerPrinterId: m.slicerPrinterId ?? undefined,
                qualityDirName: m.qualityDirName ?? undefined,
                heatedChamber: m.heatedChamber ?? false,
                maxNozzleTempC: m.maxNozzleTempC ?? undefined,
              }));
              set({ machines: mapped });
            }
          } catch (err) {
            console.error("Failed to fetch machines from backend:", err);
          }
          // 2. Fetch Machines
          try {
            const res = await adminApi.get(`${API_BASE_URL}/admin/machines/`);
            if (res.data && Array.isArray(res.data.machines) && res.data.machines.length > 0) {
              const mapped = res.data.machines.map((m: any) => ({
                id: m.id,
                name: m.name,
                model: m.model,
                buildVolume: [m.buildVolumeX || 0, m.buildVolumeY || 0, m.buildVolumeZ || 0] as [number, number, number],
                nozzleDiameter: m.nozzleSizeMm || 0,
                costPerHour: m.costPerHour || 0,
                family: m.family || 'fdm',
                processId: m.processId,
                isAvailable: m.isAvailable ?? true,
                slicerPrinterId: m.slicerPrinterId ?? undefined,
                qualityDirName: m.qualityDirName ?? undefined,
                heatedChamber: m.heatedChamber ?? false,
                maxNozzleTempC: m.maxNozzleTempC ?? undefined,
              }));
              set({ machines: mapped });
            }
          } catch (err) {
            console.error("Failed to fetch machines from backend:", err);
          }

          // 3. Fetch Processes
          try {
            const res = await adminApi.get(`${API_BASE_URL}/admin/processes/`);
            if (res.data && Array.isArray(res.data.processes) && res.data.processes.length > 0) {
              const mapped = res.data.processes.map((pr: any) => ({
                id: pr.id,
                name: pr.name,
                description: pr.description || undefined,
                family: pr.family || 'fdm',
                baseMultiplier: pr.multiplier || 1.0,
                isActive: pr.isActive ?? true,
              }));
              set({ processes: mapped });
            }
          } catch (err) {
            console.error("Failed to fetch processes from backend:", err);
          }
          // 3. Fetch Processes
          try {
            const res = await adminApi.get(`${API_BASE_URL}/admin/processes/`);
            if (res.data && Array.isArray(res.data.processes) && res.data.processes.length > 0) {
              const mapped = res.data.processes.map((pr: any) => ({
                id: pr.id,
                name: pr.name,
                description: pr.description || undefined,
                family: pr.family || 'fdm',
                baseMultiplier: pr.multiplier || 1.0,
                isActive: pr.isActive ?? true,
              }));
              set({ processes: mapped });
            }
          } catch (err) {
            console.error("Failed to fetch processes from backend:", err);
          }

          // Fetch Machine Materials — engine_config.py's entire router is
          // gated to role==="admin" (real internal pricing economics), and
          // this state is only ever read by the admin-only
          // AdminMachineMaterials.tsx page. But fetchConfigurations() itself
          // runs unconditionally for every visitor (App.tsx's root mount
          // effect), including anonymous customers — who would 401 on this
          // exact call every single page load. Skip it entirely for anyone
          // who isn't a logged-in admin instead of sending a doomed request.
          // Found live 2026-08-10 (console noise, not a security gap — the
          // backend was already correctly rejecting it).
          if (useStaffAuthStore.getState().user?.role === 'admin') {
            try {
              const res = await adminApi.get(`${API_BASE_URL}/admin/engine/machine-materials/`);
              if (res.data && Array.isArray(res.data.machineMaterials)) {
                set({ machineMaterials: res.data.machineMaterials });
              }
            } catch (err) {
              console.error("Failed to fetch machine materials from backend:", err);
            }
          }
          // Fetch Machine Materials — engine_config.py's entire router is
          // gated to role==="admin" (real internal pricing economics), and
          // this state is only ever read by the admin-only
          // AdminMachineMaterials.tsx page. But fetchConfigurations() itself
          // runs unconditionally for every visitor (App.tsx's root mount
          // effect), including anonymous customers — who would 401 on this
          // exact call every single page load. Skip it entirely for anyone
          // who isn't a logged-in admin instead of sending a doomed request.
          // Found live 2026-08-10 (console noise, not a security gap — the
          // backend was already correctly rejecting it).
          if (useStaffAuthStore.getState().user?.role === 'admin') {
            try {
              const res = await adminApi.get(`${API_BASE_URL}/admin/engine/machine-materials/`);
              if (res.data && Array.isArray(res.data.machineMaterials)) {
                set({ machineMaterials: res.data.machineMaterials });
              }
            } catch (err) {
              console.error("Failed to fetch machine materials from backend:", err);
            }
          }

          // 4. Fetch Infill Options (public endpoint — no auth needed)
          try {
            const res = await adminApi.get(`${API_BASE_URL}/infill/`);
            if (res.data && Array.isArray(res.data.infillOptions) && res.data.infillOptions.length > 0) {
              const mapped = res.data.infillOptions.map((o: any) => ({
                id: o.id,
                name: o.label,
                percent: o.percent,
                description: o.description || undefined,
              }));
              set({ infillOptions: mapped });
            }
          } catch (err) {
            console.error("Failed to fetch infill options from backend:", err);
          }
          // 4. Fetch Infill Options (public endpoint — no auth needed)
          try {
            const res = await adminApi.get(`${API_BASE_URL}/infill/`);
            if (res.data && Array.isArray(res.data.infillOptions) && res.data.infillOptions.length > 0) {
              const mapped = res.data.infillOptions.map((o: any) => ({
                id: o.id,
                name: o.label,
                percent: o.percent,
                description: o.description || undefined,
              }));
              set({ infillOptions: mapped });
            }
          } catch (err) {
            console.error("Failed to fetch infill options from backend:", err);
          }

          // 5. Fetch Precision Levels (public endpoint — no auth needed)
          try {
            const res = await adminApi.get(`${API_BASE_URL}/precision/`);
            if (res.data && Array.isArray(res.data.precisionLevels) && res.data.precisionLevels.length > 0) {
              const mapped = res.data.precisionLevels.map((o: any) => ({
                id: o.id,
                name: o.label,
                layerHeight: o.layerHeightMm,
                description: o.description || undefined,
              }));
              set({ precisionOptions: mapped });
            }
          } catch (err) {
            console.error("Failed to fetch precision levels from backend:", err);
          }
          set({ configsLoaded: true });
          // 5. Fetch Precision Levels (public endpoint — no auth needed)
          try {
            const res = await adminApi.get(`${API_BASE_URL}/precision/`);
            if (res.data && Array.isArray(res.data.precisionLevels) && res.data.precisionLevels.length > 0) {
              const mapped = res.data.precisionLevels.map((o: any) => ({
                id: o.id,
                name: o.label,
                layerHeight: o.layerHeightMm,
                description: o.description || undefined,
              }));
              set({ precisionOptions: mapped });
            }
          } catch (err) {
            console.error("Failed to fetch precision levels from backend:", err);
          }
          set({ configsLoaded: true });
        })();
        return configsFetchPromise;
      },
    }),
    {
      name: 'fracktal-admin-store',
      // configsLoaded must NOT survive a page reload via the persisted
      // snapshot — it exists specifically to distinguish "fresh fetch
      // resolved this session" from "materials array happens to be
      // non-empty" (which persisted state satisfies immediately, before
      // the real fetch even starts). Excluding it from the persisted
      // blob means it always rehydrates back to its initial `false`.
      partialize: (state) => {
        const { configsLoaded, ...rest } = state;
        return rest;
      },
    }
  )
);
