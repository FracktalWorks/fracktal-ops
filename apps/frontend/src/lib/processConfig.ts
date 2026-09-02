// ════════════════════════════════════════════════════════════════
// Process Configuration — Data-driven 3D printing process setup
// ════════════════════════════════════════════════════════════════
// Each process defines its own material list, available colors,
// and the sequence of configuration steps shown to the customer.
// ════════════════════════════════════════════════════════════════

export type ProcessId = 'FDM' | 'SLA' | 'SLS' | 'MJF' | 'DMLS';

export type ConfigStepKey = 'process' | 'material' | 'color' | 'intent' | 'resolution' | 'density' | 'quantity';

export interface ProcessMaterial {
  id: string;
  name: string;
  /** Approximate density in g/cm³ — used for mass estimate before slicer */
  density: number;
  /** Price per gram in ₹ (fallback when admin DB doesn't have this material) */
  pricePerGram: number;
}

export interface ProcessDefinition {
  id: ProcessId;
  label: string;
  /** Whether the process can be selected (false = coming soon) */
  enabled: boolean;
  /** Ordered list of config steps to show after process selection */
  steps: ConfigStepKey[];
  /** Materials available for this process */
  materials: ProcessMaterial[];
  /** Default color palette for this process */
  colors: string[];
}

// ── FDM Materials ──────────────────────────────────────────────
const FDM_MATERIALS: ProcessMaterial[] = [
  { id: 'fdm-pla',           name: 'PLA',                    density: 1.24, pricePerGram: 3   },
  { id: 'fdm-abs',           name: 'ABS',                    density: 1.04, pricePerGram: 4   },
  { id: 'fdm-petg',          name: 'PETG',                   density: 1.27, pricePerGram: 5   },
  { id: 'fdm-tpu',           name: 'TPU',                    density: 1.21, pricePerGram: 8   },
  { id: 'fdm-peek',          name: 'PEEK',                   density: 1.30, pricePerGram: 40  },
  { id: 'fdm-fr-pa6',        name: 'FR/PA6',                 density: 1.14, pricePerGram: 15  },
  { id: 'fdm-fr-peek',       name: 'FR/PEEK',                density: 1.32, pricePerGram: 50  },
  { id: 'fdm-ultem1010',     name: 'ULTEM 1010',             density: 1.27, pricePerGram: 35  },
  { id: 'fdm-ultem9085',     name: 'ULTEM 9085',             density: 1.34, pricePerGram: 35  },
  { id: 'fdm-fr-abs',        name: 'Flame-Retardant ABS',    density: 1.08, pricePerGram: 8   },
  { id: 'fdm-nylon',         name: 'Nylon',                  density: 1.15, pricePerGram: 10  },
  { id: 'fdm-pc',            name: 'PC',                     density: 1.20, pricePerGram: 12  },
  { id: 'fdm-fr-pc',         name: 'FR/PC',                  density: 1.22, pricePerGram: 18  },
  { id: 'fdm-nylon-pa12',    name: 'Nylon PA12',             density: 1.02, pricePerGram: 12  },
  { id: 'fdm-fr-pa12',       name: 'FR/PA12',                density: 1.05, pricePerGram: 16  },
];

// ── SLA Materials ──────────────────────────────────────────────
const SLA_MATERIALS: ProcessMaterial[] = [
  { id: 'sla-standard',      name: 'Standard Resin',                              density: 1.18, pricePerGram: 6   },
  { id: 'sla-tough',         name: 'Tough Resin',                                 density: 1.18, pricePerGram: 10  },
  { id: 'sla-abs-like',      name: 'ABS-Like Resin',                              density: 1.18, pricePerGram: 10  },
  { id: 'sla-durable',       name: 'Durable Resin',                               density: 1.13, pricePerGram: 12  },
  { id: 'sla-rigid',         name: 'Rigid Resin',                                 density: 1.15, pricePerGram: 14  },
  { id: 'sla-flexible',      name: 'Flexible Resin',                              density: 1.12, pricePerGram: 12  },
  { id: 'sla-elastic',       name: 'Elastic Resin',                               density: 1.10, pricePerGram: 14  },
  { id: 'sla-clear',         name: 'Clear (Transparent) Resin',                   density: 1.18, pricePerGram: 8   },
  { id: 'sla-high-temp',     name: 'High-Temperature Resin',                      density: 1.20, pricePerGram: 18  },
  { id: 'sla-castable',      name: 'Castable Resin',                              density: 1.08, pricePerGram: 20  },
  { id: 'sla-dental',        name: 'Dental Resin',                                density: 1.20, pricePerGram: 22  },
  { id: 'sla-medical',       name: 'Medical / Biocompatible Resin',               density: 1.20, pricePerGram: 25  },
  { id: 'sla-engineering',   name: 'Engineering Resin',                           density: 1.22, pricePerGram: 16  },
  { id: 'sla-ceramic',       name: 'Ceramic-Filled Resin',                        density: 1.70, pricePerGram: 20  },
  { id: 'sla-fr',            name: 'Flame-Retardant Resin',                       density: 1.25, pricePerGram: 18  },
  { id: 'sla-esd',           name: 'ESD Resin',                                   density: 1.25, pricePerGram: 18  },
  { id: 'sla-silicone',      name: 'Silicone-Like Resin',                         density: 1.10, pricePerGram: 16  },
  { id: 'sla-pp-like',       name: 'Polypropylene (PP)-Like Resin',               density: 1.05, pricePerGram: 14  },
  { id: 'sla-nylon-like',    name: 'Nylon-Like Resin',                            density: 1.15, pricePerGram: 14  },
  { id: 'sla-composite',     name: 'Composite/Filled Resin (Glass/Carbon Filled)',density: 1.30, pricePerGram: 20  },
  { id: 'sla-color',         name: 'Color Resins (Black, White, Grey, Clear)',     density: 1.18, pricePerGram: 8   },
];

// ── SLS Materials ──────────────────────────────────────────────
const SLS_MATERIALS: ProcessMaterial[] = [
  { id: 'sls-pa11',          name: 'PA11 (Nylon 11)',                    density: 1.03, pricePerGram: 12  },
  { id: 'sls-pa12',          name: 'PA12 (Nylon 12)',                    density: 1.02, pricePerGram: 10  },
  { id: 'sls-pa12-gb',       name: 'PA12 Glass Bead (PA12 GB)',          density: 1.40, pricePerGram: 14  },
  { id: 'sls-alumide',       name: 'PA12 Aluminum Filled (Alumide)',     density: 1.36, pricePerGram: 16  },
  { id: 'sls-pa6',           name: 'PA6 (Nylon 6)',                      density: 1.14, pricePerGram: 14  },
  { id: 'sls-pa6-gf',        name: 'PA6 Glass Filled (PA6 GF)',          density: 1.37, pricePerGram: 18  },
  { id: 'sls-pa6-cf',        name: 'PA6 Carbon Fiber Reinforced (PA6 CF)', density: 1.22, pricePerGram: 25  },
  { id: 'sls-pa11-cf',       name: 'PA11 Carbon Fiber Reinforced (PA11 CF)', density: 1.10, pricePerGram: 22  },
  { id: 'sls-pp',            name: 'Polypropylene (PP)',                 density: 0.90, pricePerGram: 12  },
  { id: 'sls-tpu',           name: 'TPU (Thermoplastic Polyurethane)',   density: 1.12, pricePerGram: 15  },
  { id: 'sls-tpe',           name: 'TPE (Thermoplastic Elastomer)',      density: 1.05, pricePerGram: 15  },
  { id: 'sls-peek',          name: 'PEEK',                              density: 1.30, pricePerGram: 45  },
  { id: 'sls-pekk',          name: 'PEKK',                              density: 1.28, pricePerGram: 45  },
  { id: 'sls-pps',           name: 'PPS',                               density: 1.35, pricePerGram: 35  },
  { id: 'sls-ps',            name: 'PS (Polystyrene)',                   density: 1.05, pricePerGram: 8   },
  { id: 'sls-composite',     name: 'Composite Powder Materials',        density: 1.25, pricePerGram: 20  },
  { id: 'sls-fr-nylon',      name: 'Flame Retardant Nylon Powders',     density: 1.10, pricePerGram: 18  },
  { id: 'sls-esd-nylon',     name: 'ESD Safe Nylon Powders',            density: 1.08, pricePerGram: 18  },
  { id: 'sls-bio-nylon',     name: 'Bio-Based Nylon Powders',           density: 1.02, pricePerGram: 14  },
  { id: 'sls-recycled',      name: 'Recycled Nylon Powders',            density: 1.02, pricePerGram: 8   },
];

// ── MJF Materials ──────────────────────────────────────────────
const MJF_MATERIALS: ProcessMaterial[] = [
  { id: 'mjf-pa12',          name: 'PA12 (Nylon 12)',                        density: 1.02, pricePerGram: 10  },
  { id: 'mjf-pa12-gb',       name: 'PA12 Glass Bead (PA12 GB)',              density: 1.40, pricePerGram: 14  },
  { id: 'mjf-pa11',          name: 'PA11 (Nylon 11)',                        density: 1.03, pricePerGram: 12  },
  { id: 'mjf-pa11-fr',       name: 'PA11 Flame Retardant (PA11 FR)',         density: 1.06, pricePerGram: 18  },
  { id: 'mjf-tpu',           name: 'TPU (Thermoplastic Polyurethane)',       density: 1.12, pricePerGram: 15  },
  { id: 'mjf-pp',            name: 'PP (Polypropylene)',                     density: 0.90, pricePerGram: 12  },
  { id: 'mjf-basf-tpu',      name: 'BASF Ultrasint® TPU',                   density: 1.13, pricePerGram: 18  },
  { id: 'mjf-basf-pa11',     name: 'BASF Ultrasint® PA11',                  density: 1.04, pricePerGram: 16  },
  { id: 'mjf-basf-pa6',      name: 'BASF Ultrasint® PA6',                   density: 1.14, pricePerGram: 18  },
  { id: 'mjf-basf-pp',       name: 'BASF Ultrasint® PP',                    density: 0.91, pricePerGram: 14  },
  { id: 'mjf-esd-pa12',      name: 'ESD Safe PA12',                         density: 1.06, pricePerGram: 16  },
  { id: 'mjf-cf-pa12',       name: 'Carbon Fiber Reinforced PA12',          density: 1.18, pricePerGram: 22  },
  { id: 'mjf-gf-pa12',       name: 'Glass Filled PA12',                     density: 1.38, pricePerGram: 16  },
  { id: 'mjf-hr-pa12',       name: 'High Reusability PA12',                 density: 1.02, pricePerGram: 10  },
  { id: 'mjf-flex-pa',       name: 'Flexible Polyamide Materials',          density: 1.05, pricePerGram: 14  },
  { id: 'mjf-bio-pa',        name: 'Bio-Based Polyamide Materials',         density: 1.03, pricePerGram: 14  },
  { id: 'mjf-eng-pa',        name: 'Engineering-Grade Polyamide Materials', density: 1.10, pricePerGram: 18  },
  { id: 'mjf-recycled-pa12', name: 'Recycled PA12 Materials',               density: 1.01, pricePerGram: 8   },
];

// ── Default Colors ─────────────────────────────────────────────
const DEFAULT_COLORS = ['White', 'Black', 'Red', 'Blue', 'Green', 'Yellow', 'Orange'];
const SLA_COLORS = ['White', 'Black', 'Grey', 'Clear', 'Red', 'Blue', 'Green'];

// ════════════════════════════════════════════════════════════════
// Process Definitions
// ════════════════════════════════════════════════════════════════

export const PROCESS_DEFINITIONS: ProcessDefinition[] = [
  {
    id: 'FDM',
    label: 'FDM',
    enabled: true,
    steps: ['material', 'color', 'intent', 'resolution', 'density', 'quantity'],
    materials: FDM_MATERIALS,
    colors: DEFAULT_COLORS,
  },
  {
    id: 'SLA',
    label: 'SLA',
    enabled: true,
    steps: ['material', 'color', 'quantity'],
    materials: SLA_MATERIALS,
    colors: SLA_COLORS,
  },
  {
    id: 'SLS',
    label: 'SLS',
    enabled: true,
    steps: ['material', 'color', 'quantity'],
    materials: SLS_MATERIALS,
    colors: DEFAULT_COLORS,
  },
  {
    id: 'MJF',
    label: 'MJF',
    enabled: true,
    steps: ['material', 'color', 'quantity'],
    materials: MJF_MATERIALS,
    colors: DEFAULT_COLORS,
  },
  {
    id: 'DMLS',
    label: 'DMLS',
    enabled: false,
    steps: [],
    materials: [],
    colors: [],
  },
];

// ════════════════════════════════════════════════════════════════
// Helper Functions
// ════════════════════════════════════════════════════════════════

/** Get the full definition for a process */
export function getProcessDefinition(processId: ProcessId | string | null): ProcessDefinition | undefined {
  return PROCESS_DEFINITIONS.find((p) => p.id === processId);
}

/** Get the material list for a specific process */
export function getMaterialsForProcess(processId: ProcessId | string | null): ProcessMaterial[] {
  return getProcessDefinition(processId)?.materials ?? [];
}

/** Get the config steps for a specific process */
export function getStepsForProcess(processId: ProcessId | string | null): ConfigStepKey[] {
  return getProcessDefinition(processId)?.steps ?? [];
}

/** Get colors for a specific process */
export function getColorsForProcess(processId: ProcessId | string | null): string[] {
  return getProcessDefinition(processId)?.colors ?? DEFAULT_COLORS;
}

/** Check if a process is FDM-type (has resolution + density steps) */
export function isFDMProcess(processId: ProcessId | string | null): boolean {
  const def = getProcessDefinition(processId);
  return def?.steps.includes('resolution') ?? false;
}

/** Find a ProcessMaterial by its id */
export function getProcessMaterial(processId: ProcessId | string | null, materialId: string): ProcessMaterial | undefined {
  return getMaterialsForProcess(processId).find((m) => m.id === materialId);
}
