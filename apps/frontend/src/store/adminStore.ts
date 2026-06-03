import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { MaterialOption, InfillOption, PrecisionOption } from '@/types/customer';
import type { PrinterOption, ProcessOption } from '@/types/internal';

// ===========================================
// ADMIN STORE - Configuration management
// ===========================================

interface AdminState {
  // Materials
  materials: MaterialOption[];
  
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
  // Materials
  addMaterial: (material: MaterialOption) => void;
  updateMaterial: (id: string, updates: Partial<MaterialOption>) => void;
  deleteMaterial: (id: string) => void;
  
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
}

// Default mock data
const defaultMaterials: MaterialOption[] = [
  { id: '1', name: 'PLA', colors: ['White', 'Black', 'Gray', 'Red', 'Blue', 'Green', 'Yellow', 'Orange'], pricePerGram: 8, density: 1.24, description: 'Standard PLA filament' },
  { id: '2', name: 'ABS', colors: ['White', 'Black', 'Gray', 'Red', 'Blue'], pricePerGram: 15, density: 1.04, description: 'High-strength ABS' },
  { id: '3', name: 'PETG', colors: ['Clear', 'White', 'Black', 'Blue'], pricePerGram: 15, density: 1.27, description: 'Chemical resistant PETG' },
  { id: '4', name: 'TPU', colors: ['Black', 'White', 'Clear'], pricePerGram: 30, density: 1.21, description: 'Flexible TPU' },
  { id: '5', name: 'PEEK', colors: ['Natural', 'Black'], pricePerGram: 650, density: 1.30, description: 'High-performance PEEK' },
  { id: '6', name: 'FR/PA6-CF', colors: ['Black'], pricePerGram: 35, density: 1.22, description: 'Fibre Reinforced PA6 (Carbon Fibre)' },
  { id: '7', name: 'FR/PEEK', colors: ['Black'], pricePerGram: 650, density: 1.40, description: 'Fibre Reinforced PEEK' },
  { id: '8', name: 'ULTEM-1010', colors: ['Natural', 'Black'], pricePerGram: 220, density: 1.27, description: 'ULTEM 1010 high-temp thermoplastic' },
  { id: '9', name: 'ULTEM-9085', colors: ['Tan', 'Black'], pricePerGram: 250, density: 1.34, description: 'ULTEM 9085 flame-retardant' },
  { id: '10', name: 'Flame-retardant-ABS (FR)', colors: ['White', 'Black'], pricePerGram: 20, density: 1.05, description: 'Flame-retardant ABS' },
  { id: '11', name: 'Nylon-PA', colors: ['Natural', 'Black'], pricePerGram: 25, density: 1.14, description: 'Nylon PA' },
  { id: '12', name: 'PC', colors: ['Clear', 'White', 'Black'], pricePerGram: 20, density: 1.20, description: 'Polycarbonate' },
  { id: '13', name: 'FR/PC', colors: ['Black', 'White'], pricePerGram: 40, density: 1.30, description: 'Fibre Reinforced Polycarbonate' },
  { id: '14', name: 'Nylon-PA12', colors: ['Natural', 'Black'], pricePerGram: 65, density: 1.01, description: 'Nylon PA12' },
  { id: '15', name: 'FR/PA12', colors: ['Black'], pricePerGram: 70, density: 1.15, description: 'Fibre Reinforced PA12' },
  { id: '16', name: 'Polypropylene', colors: ['Natural', 'Black'], pricePerGram: 35, density: 0.90, description: 'Polypropylene (PolyPro/Xylene)' },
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

export const useAdminStore = create<AdminState & AdminActions>()(
  persist(
    (set) => ({
      // Initial state with defaults
      materials: defaultMaterials,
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
      addMaterial: (material) =>
        set((state) => ({ materials: [...state.materials, material] })),
      updateMaterial: (id, updates) =>
        set((state) => ({
          materials: state.materials.map((m) =>
            m.id === id ? { ...m, ...updates } : m
          ),
        })),
      deleteMaterial: (id) =>
        set((state) => ({
          materials: state.materials.filter((m) => m.id !== id),
        })),

      // Infill
      addInfillOption: (option) =>
        set((state) => ({ infillOptions: [...state.infillOptions, option] })),
      updateInfillOption: (id, updates) =>
        set((state) => ({
          infillOptions: state.infillOptions.map((o) =>
            o.id === id ? { ...o, ...updates } : o
          ),
        })),
      deleteInfillOption: (id) =>
        set((state) => ({
          infillOptions: state.infillOptions.filter((o) => o.id !== id),
        })),

      // Precision
      addPrecisionOption: (option) =>
        set((state) => ({ precisionOptions: [...state.precisionOptions, option] })),
      updatePrecisionOption: (id, updates) =>
        set((state) => ({
          precisionOptions: state.precisionOptions.map((o) =>
            o.id === id ? { ...o, ...updates } : o
          ),
        })),
      deletePrecisionOption: (id) =>
        set((state) => ({
          precisionOptions: state.precisionOptions.filter((o) => o.id !== id),
        })),

      // Printers
      addPrinter: (printer) =>
        set((state) => ({ printers: [...state.printers, printer] })),
      updatePrinter: (id, updates) =>
        set((state) => ({
          printers: state.printers.map((p) =>
            p.id === id ? { ...p, ...updates } : p
          ),
        })),
      deletePrinter: (id) =>
        set((state) => ({
          printers: state.printers.filter((p) => p.id !== id),
        })),

      // Processes
      addProcess: (process) =>
        set((state) => ({ processes: [...state.processes, process] })),
      updateProcess: (id, updates) =>
        set((state) => ({
          processes: state.processes.map((p) =>
            p.id === id ? { ...p, ...updates } : p
          ),
        })),
      deleteProcess: (id) =>
        set((state) => ({
          processes: state.processes.filter((p) => p.id !== id),
        })),

      // Settings
      updateSettings: (updates) =>
        set((state) => ({
          settings: { ...state.settings, ...updates },
        })),
    }),
    {
      name: 'fracktal-admin-store',
    }
  )
);
