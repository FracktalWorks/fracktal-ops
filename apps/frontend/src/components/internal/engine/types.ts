export interface EngineSetting {
  id: string;
  key: string;
  value: number;
  unit?: string | null;
  minValue?: number | null;
  maxValue?: number | null;
  description: string;
}

export interface ProcessParameter {
  id: string;
  processFamily: string | null;
  processId?: string | null;
  key: string;
  value: number;
  unit?: string | null;
  minValue?: number | null;
  maxValue?: number | null;
  description: string;
}

export interface DfmRule {
  id: string;
  processFamily: string | null;
  processId?: string | null;
  check: string;
  threshold?: number | null;
  severity: string;
  action: string;
  isActive: boolean;
  materialId?: string | null;
  material?: { id: string; name: string } | null;
}

export interface Charge {
  id: string;
  name: string;
  processFamily: string | null;
  processId?: string | null;
  trigger: string;
  chargeType: string;
  amount: number;
  description?: string | null;
  isActive: boolean;
}

export interface BacktestResult {
  oldPrice: number;
  newPrice: number;
}

// FDM has no ProcessParameter rows by design — its time/mass come from the
// real slicer, not fixed parameters. These 4 EngineSetting keys are its only
// process-specific fallbacks (verified against pricing_engine.py: each is
// read exclusively in the FDM code path, never by process_models.py).
export const FDM_ONLY_SETTING_KEYS = new Set([
  'support_cost_factor',
  'default_printer_cost_per_hour',
  'default_rate_per_gram',
  'default_density',
]);
