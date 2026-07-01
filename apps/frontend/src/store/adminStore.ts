import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { MaterialOption, InfillOption, PrecisionOption } from '@/types/customer';
import type { PrinterOption, ProcessOption } from '@/types/internal';
import axios from 'axios';
import { useAuthStore } from '@/store/authStore';

const API_BASE_URL = import.meta.env.VITE_API_URL || '';

// Create an axios instance that attaches auth headers
const adminApi = axios.create({ baseURL: API_BASE_URL });
adminApi.interceptors.request.use((config) => {
  const token = useAuthStore.getState().token;
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// ===========================================
// ADMIN STORE - Configuration management
// ===========================================

interface AdminState {
  // Fracktal Materials (DB-backed)
  materials: MaterialOption[];

  // Generic Materials (manually entered, local store)
  genericMaterials: MaterialOption[];
  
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

  // Sync Configurations
  fetchConfigurations: () => Promise<void>;
}

// Default mock data
const defaultMaterials: MaterialOption[] = [
  { id: '1', name: 'PLA', colors: ['White', 'Black', 'Gray', 'Red', 'Blue', 'Green', 'Yellow', 'Orange'], pricePerGram: 8, density: 1.24, description: 'Standard PLA filament' },
  { id: '2', name: 'ABS', colors: ['White', 'Black', 'Gray', 'Red', 'Blue'], pricePerGram: 15, density: 1.10, description: 'High-strength ABS' },
  { id: '3', name: 'PETG', colors: ['Clear', 'White', 'Black', 'Blue'], pricePerGram: 15, density: 1.38, description: 'Chemical resistant PETG' },
  { id: '4', name: 'TPU', colors: ['Black', 'White', 'Clear'], pricePerGram: 30, density: 1.23, description: 'Flexible TPU' },
  { id: '5', name: 'PEEK', colors: ['Natural', 'Black'], pricePerGram: 650, density: 1.30, description: 'High-performance PEEK' },
  { id: '6', name: 'FR/PA6-CF', colors: ['Black'], pricePerGram: 35, density: 1.22, description: 'Fibre Reinforced PA6 (Carbon Fibre)' },
  { id: '7', name: 'FR/PEEK', colors: ['Black'], pricePerGram: 650, density: 1.40, description: 'Fibre Reinforced PEEK' },
  { id: '8', name: 'ULTEM-1010', colors: ['Natural', 'Black'], pricePerGram: 220, density: 1.27, description: 'ULTEM 1010 high-temp thermoplastic' },
  { id: '9', name: 'ULTEM-9085', colors: ['Tan', 'Black'], pricePerGram: 250, density: 1.34, description: 'ULTEM 9085 flame-retardant' },
  { id: '10', name: 'Flame-retardant-ABS (FR)', colors: ['White', 'Black'], pricePerGram: 20, density: 1.05, description: 'Flame-retardant ABS' },
  { id: '11', name: 'Nylon-PA', colors: ['Natural', 'Black'], pricePerGram: 25, density: 1.14, description: 'Nylon PA' },
  { id: '12', name: 'PC', colors: ['Clear', 'White', 'Black'], pricePerGram: 20, density: 1.19, description: 'Polycarbonate' },
  { id: '13', name: 'FR/PC', colors: ['Black', 'White'], pricePerGram: 40, density: 1.30, description: 'Fibre Reinforced Polycarbonate' },
  { id: '14', name: 'Nylon-PA12', colors: ['Natural', 'Black'], pricePerGram: 65, density: 1.01, description: 'Nylon PA12' },
  { id: '15', name: 'FR/PA12', colors: ['Black'], pricePerGram: 70, density: 1.15, description: 'Fibre Reinforced PA12' },
  { id: '16', name: 'Polypropylene', colors: ['Natural', 'Black'], pricePerGram: 35, density: 0.89, description: 'Polypropylene (PolyPro/Xylene)' },
];

const defaultInfillOptions: InfillOption[] = [];

const defaultPrecisionOptions: PrecisionOption[] = [];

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

export const useAdminStore = create<AdminState & AdminActions>()(
  persist(
    (set) => ({
      // Initial state with defaults
      materials: defaultMaterials,
      genericMaterials: [],
      infillOptions: defaultInfillOptions,
      precisionOptions: defaultPrecisionOptions,
      printers: defaultPrinters,
      processes: defaultProcesses,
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
      addMaterial: async (material) => {
        try {
          await adminApi.post(`${API_BASE_URL}/admin/materials/`, {
            name: material.name,
            colors: material.colors,
            density: material.density,
            pricePerGram: Math.round(material.pricePerGram),
            description: material.description,
            isActive: true,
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
          });
        } catch (err) {
          console.error("Failed to update material in backend:", err);
        }
        set((state) => ({
          materials: state.materials.map((m) =>
            m.id === id ? { ...m, ...updates } : m
          ),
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
        set((state) => ({
          infillOptions: state.infillOptions.map((o) =>
            o.id === id ? { ...o, ...updates } : o
          ),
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
        set((state) => ({
          precisionOptions: state.precisionOptions.map((o) =>
            o.id === id ? { ...o, ...updates } : o
          ),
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
        set((state) => ({
          printers: state.printers.map((p) =>
            p.id === id ? { ...p, ...updates } : p
          ),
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
        set((state) => ({
          processes: state.processes.map((p) =>
            p.id === id ? { ...p, ...updates } : p
          ),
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

      // Settings
      updateSettings: (updates) =>
        set((state) => ({
          settings: { ...state.settings, ...updates },
        })),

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
    }),
    {
      name: 'fracktal-admin-store',
    }
  )
);
