import type { Material, Process, Infill, Precision, Printer, Quote, DashboardStats } from '@/types';

export const mockMaterials: Material[] = [
  { id: '1', name: 'PLA', density: 1.24, costPerKg: 8000, speedFactor: 1.0, supportFactor: 1.0, color: '#22c55e', available: true },
  { id: '2', name: 'ABS', density: 1.10, costPerKg: 15000, speedFactor: 0.9, supportFactor: 1.1, color: '#3b82f6', available: true },
  { id: '3', name: 'PETG', density: 1.38, costPerKg: 15000, speedFactor: 0.85, supportFactor: 1.05, color: '#a855f7', available: true },
  { id: '4', name: 'TPU', density: 1.23, costPerKg: 30000, speedFactor: 0.5, supportFactor: 1.3, color: '#ef4444', available: true },
  { id: '5', name: 'PEEK', density: 1.30, costPerKg: 650000, speedFactor: 0.6, supportFactor: 1.4, color: '#d97706', available: true },
  { id: '6', name: 'FR/PA6-CF', density: 1.22, costPerKg: 35000, speedFactor: 0.7, supportFactor: 1.2, color: '#374151', available: true },
  { id: '7', name: 'FR/PEEK', density: 1.40, costPerKg: 650000, speedFactor: 0.55, supportFactor: 1.5, color: '#1e3a5f', available: true },
  { id: '8', name: 'ULTEM-1010', density: 1.27, costPerKg: 220000, speedFactor: 0.6, supportFactor: 1.3, color: '#b45309', available: true },
  { id: '9', name: 'ULTEM-9085', density: 1.34, costPerKg: 250000, speedFactor: 0.6, supportFactor: 1.3, color: '#92400e', available: true },
  { id: '10', name: 'Flame-retardant-ABS (FR)', density: 1.05, costPerKg: 20000, speedFactor: 0.85, supportFactor: 1.1, color: '#dc2626', available: true },
  { id: '11', name: 'Nylon-PA', density: 1.14, costPerKg: 25000, speedFactor: 0.7, supportFactor: 1.2, color: '#f59e0b', available: true },
  { id: '12', name: 'PC', density: 1.19, costPerKg: 20000, speedFactor: 0.75, supportFactor: 1.15, color: '#6366f1', available: true },
  { id: '13', name: 'FR/PC', density: 1.30, costPerKg: 40000, speedFactor: 0.65, supportFactor: 1.25, color: '#4338ca', available: true },
  { id: '14', name: 'Nylon-PA12', density: 1.01, costPerKg: 65000, speedFactor: 0.65, supportFactor: 1.2, color: '#ca8a04', available: true },
  { id: '15', name: 'FR/PA12', density: 1.15, costPerKg: 70000, speedFactor: 0.6, supportFactor: 1.25, color: '#854d0e', available: true },
  { id: '16', name: 'Polypropylene', density: 0.89, costPerKg: 35000, speedFactor: 0.8, supportFactor: 1.1, color: '#16a34a', available: true },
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
      surfaceAreaCost: 0,
      startupCost: 10.00,
      margin: 18.13,
      marginPercent: 25,
      unitPrice: 9.06,
      totalPrice: 90.63,
      calculatedPrice: 9.06,
      minimumApplied: false,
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
      surfaceAreaCost: 0,
      startupCost: 10.00,
      margin: 13.18,
      marginPercent: 25,
      unitPrice: 2.64,
      totalPrice: 65.88,
      calculatedPrice: 2.64,
      minimumApplied: false,
    },
  },
];
