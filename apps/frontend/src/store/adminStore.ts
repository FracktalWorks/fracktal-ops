import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { MaterialOption, InfillOption, PrecisionOption } from '@/types/customer';
import type { PrinterOption, ProcessOption } from '@/types/internal';
<<<<<<< HEAD
import axios from 'axios';
import { useAuthStore } from '@/store/authStore';

const API_BASE_URL = import.meta.env.VITE_API_URL || (import.meta.env.DEV ? 'http://localhost:8001/api' : '/api');

// Create an axios instance that attaches auth headers
const adminApi = axios.create({ baseURL: API_BASE_URL });
adminApi.interceptors.request.use((config) => {
  const token = useAuthStore.getState().token;
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});
=======
>>>>>>> 0e844a61 (first commit)

// ===========================================
// ADMIN STORE - Configuration management
// ===========================================

interface AdminState {
<<<<<<< HEAD
  // Fracktal Materials (DB-backed)
  materials: MaterialOption[];

  // Generic Materials (manually entered, local store)
  genericMaterials: MaterialOption[];
=======
  // Materials
  materials: MaterialOption[];
>>>>>>> 0e844a61 (first commit)
  
  // Infill options
  infillOptions: InfillOption[];
  
  // Precision options
  precisionOptions: PrecisionOption[];
  
  // Printers (internal only)
  printers: PrinterOption[];
  
  // Processes (internal only)
  processes: ProcessOption[];
  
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
<<<<<<< HEAD
  // Fracktal Materials
  addMaterial: (material: MaterialOption) => void;
  updateMaterial: (id: string, updates: Partial<MaterialOption>) => void;
  deleteMaterial: (id: string) => void;

  // Generic Materials
  addGenericMaterial: (material: MaterialOption) => void;
  updateGenericMaterial: (id: string, updates: Partial<MaterialOption>) => void;
  deleteGenericMaterial: (id: string) => void;
=======
  // Materials
  addMaterial: (material: MaterialOption) => void;
  updateMaterial: (id: string, updates: Partial<MaterialOption>) => void;
  deleteMaterial: (id: string) => void;
>>>>>>> 0e844a61 (first commit)
  
  // Infill
  addInfillOption: (option: InfillOption) => void;
  updateInfillOption: (id: string, updates: Partial<InfillOption>) => void;
  deleteInfillOption: (id: string) => void;
  
  // Precision
  addPrecisionOption: (option: PrecisionOption) => void;
  updatePrecisionOption: (id: string, updates: Partial<PrecisionOption>) => void;
  deletePrecisionOption: (id: string) => void;
  
  // Printers
  addPrinter: (printer: PrinterOption) => void;
  updatePrinter: (id: string, updates: Partial<PrinterOption>) => void;
  deletePrinter: (id: string) => void;
  
  // Processes
  addProcess: (process: ProcessOption) => void;
  updateProcess: (id: string, updates: Partial<ProcessOption>) => void;
  deleteProcess: (id: string) => void;
  
  // Settings
  updateSettings: (updates: Partial<AdminState['settings']>) => void;
<<<<<<< HEAD

  // Sync Configurations
  fetchConfigurations: () => Promise<void>;
}

=======
}

// Default mock data
const defaultMaterials: MaterialOption[] = [
  { id: '1', name: 'PLA', colors: ['White', 'Black', 'Gray', 'Red', 'Blue', 'Green', 'Yellow', 'Orange'], pricePerGram: 0.05, description: 'Standard PLA filament' },
  { id: '2', name: 'ABS', colors: ['White', 'Black', 'Gray', 'Red', 'Blue'], pricePerGram: 0.06, description: 'High-strength ABS' },
  { id: '3', name: 'PETG', colors: ['Clear', 'White', 'Black', 'Blue'], pricePerGram: 0.07, description: 'Chemical resistant PETG' },
  { id: '4', name: 'TPU', colors: ['Black', 'White', 'Clear'], pricePerGram: 0.12, description: 'Flexible TPU' },
  { id: '5', name: 'Nylon', colors: ['Natural', 'Black'], pricePerGram: 0.15, description: 'Engineering-grade Nylon' },
];

const defaultInfillOptions: InfillOption[] = [
  { id: '1', name: 'Light', percent: 10, description: 'Decorative parts, low stress' },
  { id: '2', name: 'Standard', percent: 20, description: 'General purpose' },
  { id: '3', name: 'Medium', percent: 40, description: 'Moderate strength' },
  { id: '4', name: 'Strong', percent: 60, description: 'High strength parts' },
  { id: '5', name: 'Solid', percent: 100, description: 'Maximum strength' },
];

const defaultPrecisionOptions: PrecisionOption[] = [
  { id: '1', name: 'Draft', layerHeight: 0.3, description: 'Fast printing, visible layers' },
  { id: '2', name: 'Standard', layerHeight: 0.2, description: 'Balanced quality and speed' },
  { id: '3', name: 'Fine', layerHeight: 0.1, description: 'High detail, smooth finish' },
];

const defaultPrinters: PrinterOption[] = [
  { id: '1', name: 'Julia Pro', model: 'Fracktal Julia Pro', buildVolume: [200, 200, 200], nozzleDiameter: 0.4, costPerHour: 150, isAvailable: true },
  { id: '2', name: 'Julia Extended', model: 'Fracktal Julia Extended', buildVolume: [200, 200, 400], nozzleDiameter: 0.4, costPerHour: 180, isAvailable: true },
  { id: '3', name: 'Julia Advanced', model: 'Fracktal Julia Advanced', buildVolume: [300, 300, 300], nozzleDiameter: 0.4, costPerHour: 200, isAvailable: true },
  { id: '4', name: 'Piocreat G12', model: 'Piocreat G12', buildVolume: [1000, 1000, 1000], nozzleDiameter: 0.8, costPerHour: 350, isAvailable: false },
];

const defaultProcesses: ProcessOption[] = [
  { id: '1', name: 'FDM', description: 'Fused Deposition Modeling', baseMultiplier: 1.0 },
  { id: '2', name: 'SLA', description: 'Stereolithography', baseMultiplier: 2.5 },
  { id: '3', name: 'SLS', description: 'Selective Laser Sintering', baseMultiplier: 3.0 },
];

>>>>>>> 0e844a61 (first commit)
export const useAdminStore = create<AdminState & AdminActions>()(
  persist(
    (set) => ({
      // Initial state with defaults
<<<<<<< HEAD
      materials: [],
      genericMaterials: [],
      infillOptions: [],
      precisionOptions: [
        { id: 'opt-ultra', name: 'Ultra', layerHeight: 0.1 },
        { id: 'opt-high', name: 'High', layerHeight: 0.15 },
        { id: 'opt-normal', name: 'Normal', layerHeight: 0.2 },
        { id: 'opt-low', name: 'Low', layerHeight: 0.3 },
      ],
      printers: [],
      processes: [],
=======
      materials: defaultMaterials,
      infillOptions: defaultInfillOptions,
      precisionOptions: defaultPrecisionOptions,
      printers: defaultPrinters,
      processes: defaultProcesses,
>>>>>>> 0e844a61 (first commit)
      settings: {
        companyName: 'Fracktal Works',
        companyEmail: 'quotes@fracktal.in',
        defaultTaxRate: 18,
        defaultMargin: 35,
        maxFileSize: 40 * 1024 * 1024, // 40MB
        maxFilesPerUpload: 50,
        quoteValidityDays: 30,
      },

      // Materials
<<<<<<< HEAD
      addMaterial: async (material) => {
        try {
          await adminApi.post(`${API_BASE_URL}/admin/materials/`, {
            name: material.name,
            colors: material.colors,
            density: material.density,
            pricePerGram: Math.round(material.pricePerGram),
            description: material.description,
            isActive: true,
            marginPercent: material.marginPercent,
            pricePerArea: material.pricePerArea,
            startupCostBase: material.startupCostBase,
            printerCostPerHour: material.printerCostPerHour,
          });
        } catch (err) {
          console.error("Failed to add material in backend:", err);
        }
        set((state) => ({ materials: [...state.materials, material] }));
      },
      updateMaterial: async (id, updates) => {
        try {
          await adminApi.patch(`${API_BASE_URL}/admin/materials/${id}`, {
            name: updates.name,
            colors: updates.colors,
            density: updates.density,
            pricePerGram: updates.pricePerGram !== undefined ? Math.round(updates.pricePerGram) : undefined,
            description: updates.description,
            marginPercent: updates.marginPercent,
            pricePerArea: updates.pricePerArea,
            startupCostBase: updates.startupCostBase,
            printerCostPerHour: updates.printerCostPerHour,
          });
        } catch (err) {
          console.error("Failed to update material in backend:", err);
        }
=======
      addMaterial: (material) =>
        set((state) => ({ materials: [...state.materials, material] })),
      updateMaterial: (id, updates) =>
>>>>>>> 0e844a61 (first commit)
        set((state) => ({
          materials: state.materials.map((m) =>
            m.id === id ? { ...m, ...updates } : m
          ),
<<<<<<< HEAD
        }));
      },
      deleteMaterial: async (id) => {
        try {
          await adminApi.delete(`${API_BASE_URL}/admin/materials/${id}`);
        } catch (err) {
          console.error("Failed to delete material in backend:", err);
        }
        set((state) => ({
          materials: state.materials.filter((m) => m.id !== id),
        }));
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
          const res = await adminApi.post(`${API_BASE_URL}/admin/infill/`, {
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
        } catch (err) {
          console.error("Failed to add infill option in backend:", err);
        }
      },
      updateInfillOption: async (id, updates) => {
        try {
          await adminApi.patch(`${API_BASE_URL}/admin/infill/${id}`, {
            label: updates.name,
            percent: updates.percent,
            description: updates.description,
          });
        } catch (err) {
          console.error("Failed to update infill option in backend:", err);
        }
=======
        })),
      deleteMaterial: (id) =>
        set((state) => ({
          materials: state.materials.filter((m) => m.id !== id),
        })),

      // Infill
      addInfillOption: (option) =>
        set((state) => ({ infillOptions: [...state.infillOptions, option] })),
      updateInfillOption: (id, updates) =>
>>>>>>> 0e844a61 (first commit)
        set((state) => ({
          infillOptions: state.infillOptions.map((o) =>
            o.id === id ? { ...o, ...updates } : o
          ),
<<<<<<< HEAD
        }));
      },
      deleteInfillOption: async (id) => {
        try {
          await adminApi.delete(`${API_BASE_URL}/admin/infill/${id}`);
        } catch (err) {
          console.error("Failed to delete infill option in backend:", err);
        }
        set((state) => ({
          infillOptions: state.infillOptions.filter((o) => o.id !== id),
        }));
      },

      // Precision
      addPrecisionOption: async (option) => {
        try {
          const res = await adminApi.post(`${API_BASE_URL}/admin/precision/`, {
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
        } catch (err) {
          console.error("Failed to add precision option in backend:", err);
        }
      },
      updatePrecisionOption: async (id, updates) => {
        try {
          await adminApi.patch(`${API_BASE_URL}/admin/precision/${id}`, {
            name: updates.name,
            sizeInMm: updates.layerHeight,
            description: updates.description,
          });
        } catch (err) {
          console.error("Failed to update precision option in backend:", err);
        }
=======
        })),
      deleteInfillOption: (id) =>
        set((state) => ({
          infillOptions: state.infillOptions.filter((o) => o.id !== id),
        })),

      // Precision
      addPrecisionOption: (option) =>
        set((state) => ({ precisionOptions: [...state.precisionOptions, option] })),
      updatePrecisionOption: (id, updates) =>
>>>>>>> 0e844a61 (first commit)
        set((state) => ({
          precisionOptions: state.precisionOptions.map((o) =>
            o.id === id ? { ...o, ...updates } : o
          ),
<<<<<<< HEAD
        }));
      },
      deletePrecisionOption: async (id) => {
        try {
          await adminApi.delete(`${API_BASE_URL}/admin/precision/${id}`);
        } catch (err) {
          console.error("Failed to delete precision option in backend:", err);
        }
        set((state) => ({
          precisionOptions: state.precisionOptions.filter((o) => o.id !== id),
        }));
      },

      // Printers
      addPrinter: async (printer) => {
        try {
          await adminApi.post(`${API_BASE_URL}/admin/printers/`, {
            name: printer.name,
            model: printer.model,
            buildVolumeX: printer.buildVolume[0],
            buildVolumeY: printer.buildVolume[1],
            buildVolumeZ: printer.buildVolume[2],
            nozzleSizeMm: printer.nozzleDiameter,
            costPerHour: printer.costPerHour,
            isAvailable: printer.isAvailable,
          });
        } catch (err) {
          console.error("Failed to add printer in backend:", err);
        }
        set((state) => ({ printers: [...state.printers, printer] }));
      },
      updatePrinter: async (id, updates) => {
        try {
          await adminApi.patch(`${API_BASE_URL}/admin/printers/${id}`, {
            name: updates.name,
            model: updates.model,
            buildVolumeX: updates.buildVolume?.[0],
            buildVolumeY: updates.buildVolume?.[1],
            buildVolumeZ: updates.buildVolume?.[2],
            nozzleSizeMm: updates.nozzleDiameter,
            costPerHour: updates.costPerHour,
            isAvailable: updates.isAvailable,
          });
        } catch (err) {
          console.error("Failed to update printer in backend:", err);
        }
=======
        })),
      deletePrecisionOption: (id) =>
        set((state) => ({
          precisionOptions: state.precisionOptions.filter((o) => o.id !== id),
        })),

      // Printers
      addPrinter: (printer) =>
        set((state) => ({ printers: [...state.printers, printer] })),
      updatePrinter: (id, updates) =>
>>>>>>> 0e844a61 (first commit)
        set((state) => ({
          printers: state.printers.map((p) =>
            p.id === id ? { ...p, ...updates } : p
          ),
<<<<<<< HEAD
        }));
      },
      deletePrinter: async (id) => {
        try {
          await adminApi.delete(`${API_BASE_URL}/admin/printers/${id}`);
        } catch (err) {
          console.error("Failed to delete printer in backend:", err);
        }
        set((state) => ({
          printers: state.printers.filter((p) => p.id !== id),
        }));
      },

      // Processes
      addProcess: async (process) => {
        try {
          await adminApi.post(`${API_BASE_URL}/admin/processes/`, {
            name: process.name,
            description: process.description,
            multiplier: process.baseMultiplier,
            isActive: true,
          });
        } catch (err) {
          console.error("Failed to add process in backend:", err);
        }
        set((state) => ({ processes: [...state.processes, process] }));
      },
      updateProcess: async (id, updates) => {
        try {
          await adminApi.patch(`${API_BASE_URL}/admin/processes/${id}`, {
            name: updates.name,
            description: updates.description,
            multiplier: updates.baseMultiplier,
          });
        } catch (err) {
          console.error("Failed to update process in backend:", err);
        }
=======
        })),
      deletePrinter: (id) =>
        set((state) => ({
          printers: state.printers.filter((p) => p.id !== id),
        })),

      // Processes
      addProcess: (process) =>
        set((state) => ({ processes: [...state.processes, process] })),
      updateProcess: (id, updates) =>
>>>>>>> 0e844a61 (first commit)
        set((state) => ({
          processes: state.processes.map((p) =>
            p.id === id ? { ...p, ...updates } : p
          ),
<<<<<<< HEAD
        }));
      },
      deleteProcess: async (id) => {
        try {
          await adminApi.delete(`${API_BASE_URL}/admin/processes/${id}`);
        } catch (err) {
          console.error("Failed to delete process in backend:", err);
        }
        set((state) => ({
          processes: state.processes.filter((p) => p.id !== id),
        }));
      },
=======
        })),
      deleteProcess: (id) =>
        set((state) => ({
          processes: state.processes.filter((p) => p.id !== id),
        })),
>>>>>>> 0e844a61 (first commit)

      // Settings
      updateSettings: (updates) =>
        set((state) => ({
          settings: { ...state.settings, ...updates },
        })),
<<<<<<< HEAD

      // Sync Configurations
      fetchConfigurations: async () => {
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
              marginPercent: m.marginPercent ?? undefined,
              pricePerArea: m.pricePerArea ?? undefined,
              startupCostBase: m.startupCostBase ?? undefined,
              printerCostPerHour: m.printerCostPerHour ?? undefined,
            }));
            set({ materials: mapped });
          }
        } catch (err) {
          console.error("Failed to fetch materials from backend:", err);
        }

        // 2. Fetch Printers
        try {
          const res = await adminApi.get(`${API_BASE_URL}/admin/printers/`);
          if (res.data && Array.isArray(res.data.printers) && res.data.printers.length > 0) {
            const mapped = res.data.printers.map((p: any) => ({
              id: p.id,
              name: p.name,
              model: p.model,
              buildVolume: [p.buildVolumeX || 0, p.buildVolumeY || 0, p.buildVolumeZ || 0] as [number, number, number],
              nozzleDiameter: p.nozzleSizeMm || 0,
              costPerHour: p.costPerHour || 0,
              isAvailable: p.isAvailable ?? true,
            }));
            set({ printers: mapped });
          }
        } catch (err) {
          console.error("Failed to fetch printers from backend:", err);
        }

        // 3. Fetch Processes
        try {
          const res = await adminApi.get(`${API_BASE_URL}/admin/processes/`);
          if (res.data && Array.isArray(res.data.processes) && res.data.processes.length > 0) {
            const mapped = res.data.processes.map((pr: any) => ({
              id: pr.id,
              name: pr.name,
              description: pr.description || undefined,
              baseMultiplier: pr.multiplier || 1.0,
            }));
            set({ processes: mapped });
          }
        } catch (err) {
          console.error("Failed to fetch processes from backend:", err);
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
      },
=======
>>>>>>> 0e844a61 (first commit)
    }),
    {
      name: 'fracktal-admin-store',
    }
  )
);
