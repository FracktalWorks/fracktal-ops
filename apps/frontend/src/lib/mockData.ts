import type { Material, Process, Infill, Precision, Printer, Quote, DashboardStats } from '@/types';

export const mockMaterials: Material[] = [
  { id: '1', name: 'PLA', density: 1.24, costPerKg: 25, speedFactor: 1.0, supportFactor: 1.0, color: '#22c55e', available: true },
  { id: '2', name: 'ABS', density: 1.04, costPerKg: 30, speedFactor: 0.9, supportFactor: 1.1, color: '#3b82f6', available: true },
  { id: '3', name: 'PETG', density: 1.27, costPerKg: 35, speedFactor: 0.85, supportFactor: 1.05, color: '#a855f7', available: true },
  { id: '4', name: 'Nylon', density: 1.14, costPerKg: 55, speedFactor: 0.7, supportFactor: 1.2, color: '#f59e0b', available: true },
  { id: '5', name: 'TPU', density: 1.21, costPerKg: 45, speedFactor: 0.5, supportFactor: 1.3, color: '#ef4444', available: false },
];

export const mockProcesses: Process[] = [
  { id: '1', name: 'FDM', description: 'Fused Deposition Modeling', parameters: {} },
  { id: '2', name: 'SLS', description: 'Selective Laser Sintering', parameters: {} },
  { id: '3', name: 'MJF', description: 'Multi Jet Fusion', parameters: {} },
];

export const mockInfills: Infill[] = [
  { id: '1', name: 'Hollow', percentage: 0, description: 'No internal structure' },
  { id: '2', name: 'Light', percentage: 15, description: 'Light internal support' },
  { id: '3', name: 'Standard', percentage: 25, description: 'Balanced strength and weight' },
  { id: '4', name: 'Dense', percentage: 50, description: 'Strong internal structure' },
  { id: '5', name: 'Solid', percentage: 100, description: 'Maximum strength' },
];

export const mockPrecisions: Precision[] = [
  { id: '1', name: 'Draft', layerHeight: 0.3, description: 'Fast print, visible layers' },
  { id: '2', name: 'Standard', layerHeight: 0.2, description: 'Good balance' },
  { id: '3', name: 'Fine', layerHeight: 0.1, description: 'Smooth finish' },
  { id: '4', name: 'Ultra', layerHeight: 0.05, description: 'Maximum detail' },
];

export const mockPrinters: Printer[] = [
  { id: '1', name: 'Julia Pro', costPerHour: 15, nozzleDiameter: 0.4, buildVolume: { x: 200, y: 200, z: 200 }, available: true },
  { id: '2', name: 'Julia Extended', costPerHour: 20, nozzleDiameter: 0.4, buildVolume: { x: 300, y: 300, z: 400 }, available: true },
  { id: '3', name: 'Julia Industrial', costPerHour: 35, nozzleDiameter: 0.6, buildVolume: { x: 500, y: 500, z: 500 }, available: true },
];

export const mockDashboardStats: DashboardStats = {
  totalQuotes: 1247,
  quotesThisWeek: 86,
  avgQuoteValue: 245.50,
  conversionRate: 34.2,
};

export const mockRecentQuotes: Quote[] = [
  {
    id: '1',
    fileName: 'bracket_v2.stl',
    fileSize: 2400000,
    createdAt: new Date(Date.now() - 1000 * 60 * 30).toISOString(),
    status: 'ready',
    quantity: 10,
    pricing: {
      materialCost: 12.50,
      machineTimeCost: 45.00,
      supportCost: 5.00,
      startupCost: 10.00,
      margin: 18.13,
      unitPrice: 9.06,
      totalPrice: 90.63,
    },
  },
  {
    id: '2',
    fileName: 'housing_assembly.step',
    fileSize: 8500000,
    createdAt: new Date(Date.now() - 1000 * 60 * 120).toISOString(),
    status: 'slicing',
    quantity: 5,
  },
  {
    id: '3',
    fileName: 'gear_prototype.3mf',
    fileSize: 1200000,
    createdAt: new Date(Date.now() - 1000 * 60 * 60 * 5).toISOString(),
    status: 'ready',
    quantity: 25,
    pricing: {
      materialCost: 8.20,
      machineTimeCost: 32.00,
      supportCost: 2.50,
      startupCost: 10.00,
      margin: 13.18,
      unitPrice: 2.64,
      totalPrice: 65.88,
    },
  },
];
