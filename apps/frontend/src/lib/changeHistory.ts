// Change history (#611): turns the config audit log's raw records into
// words staff recognise. The backend stores each change as
// {scope, key, oldValue, newValue}; scope names the table and key is built
// by each route (see apps/backend/app/api/routes/*: write_audit calls).

export interface AuditChange {
  scope: string;
  key: string;
  oldValue: unknown;
  newValue: unknown;
}

export interface AuditEntry {
  id: string;
  action: 'create' | 'update' | 'delete' | string;
  createdAt: string;
  changes: AuditChange[];
  user: { id: string; name: string | null; email: string | null; role: string | null } | null;
}

export interface AuditPage {
  audit: AuditEntry[];
  nextCursor: string | null;
}

export interface Area {
  scope: string;
  label: string;
  adminOnly?: boolean;
}

/** Every area the backend records, in the order staff meet them in the sidebar. */
export const AREAS: Area[] = [
  { scope: 'Material', label: 'Materials' },
  { scope: 'Precision', label: 'Precision' },
  { scope: 'Infill', label: 'Infill' },
  { scope: 'Machine', label: 'Machines' },
  { scope: 'MachineMaterial', label: 'Material × machine rates' },
  { scope: 'Process', label: 'Processes' },
  { scope: 'EngineSetting', label: 'Engine settings' },
  { scope: 'ProcessParameter', label: 'Process parameters' },
  { scope: 'ParameterSet', label: 'Quality presets' },
  { scope: 'DfmRule', label: 'DFM rules' },
  { scope: 'PostProcessingCharge', label: 'Charges' },
  { scope: 'AppSetting', label: 'App settings', adminOnly: true },
];

export function areaLabel(scope: string): string {
  return AREAS.find((a) => a.scope === scope)?.label ?? humanize(scope);
}

const ACTIONS: Record<string, string> = { create: 'Added', update: 'Changed', delete: 'Removed' };

export function actionLabel(action: string): string {
  return ACTIONS[action] ?? humanize(action);
}

/** "pricePerGram" / "DEFAULT_MARGIN_PERCENT" / "slicer_material_key" → "Price per gram" etc. */
export function humanize(raw: string): string {
  const words = raw
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/[_\-.]+/g, ' ')
    .trim()
    .toLowerCase();
  if (!words) return raw;
  return words.charAt(0).toUpperCase() + words.slice(1);
}

// Fields whose unit matters when reading a price change.
const FIELD_LABELS: Record<string, string> = {
  pricePerGram: 'Price per gram (₹)',
  pricePerArea: 'Price per area (₹)',
  startupCostBase: 'Startup cost (₹)',
  machineCostPerHour: 'Machine cost per hour (₹)',
  costPerHour: 'Cost per hour (₹)',
  costPerHourOverride: 'Cost per hour (₹)',
  marginPercent: 'Margin (%)',
  layerHeightMm: 'Layer height (mm)',
  nozzleSizeMm: 'Nozzle size (mm)',
  density: 'Density (g/cm³)',
  isActive: 'Active',
  isAvailable: 'Available',
  processId: 'Process',
  machineId: 'Machine',
  materialId: 'Material',
};

export function fieldLabel(field: string): string {
  return FIELD_LABELS[field] ?? humanize(field);
}

// How many dot-separated parts of `key` name the record (the rest, on an
// update, is the field). Keys are built as e.g. "PLA.pricePerGram",
// "<machineId>.<materialId>.costPerHourOverride", "FDM.overhang.threshold".
const IDENTITY_PARTS: Record<string, number> = {
  MachineMaterial: 2,
  ProcessParameter: 2,
  DfmRule: 2,
  ParameterSet: 2,
};

// Scopes whose key is one setting name, never "record.field".
const SETTING_KEYS = new Set(['EngineSetting', 'AppSetting']);

export interface ChangeLabel {
  /** The record that changed: "PLA", "Julia Pro · PLA", "Default margin percent". */
  item: string;
  /** The field that changed, on an update of a record with several fields. */
  field: string | null;
  /** That field's stored name, for formatting its values (ids → names). */
  rawField: string | null;
}

/**
 * Splits a change key into what changed and which field, from the right so a
 * record name containing a dot ("PETG 1.75") stays whole. `names` maps ids
 * to names for keys that store ids (machine rates).
 */
export function describeChange(change: AuditChange, action: string, names: Record<string, string> = {}): ChangeLabel {
  if (SETTING_KEYS.has(change.scope)) return { item: humanize(change.key), field: null, rawField: null };

  const parts = change.key.split('.');
  const identity = IDENTITY_PARTS[change.scope] ?? 1;
  let rawField: string | null = null;
  if (action === 'update' && parts.length > identity) {
    rawField = parts.pop() as string;
  }
  const field = rawField ? fieldLabel(rawField) : null;

  if (change.scope === 'MachineMaterial') {
    const ids = parts.length === 2 ? parts : [parts.join('.')];
    return { item: ids.map((id) => names[id] ?? 'Unknown').join(' · '), field, rawField };
  }
  if (change.scope === 'ProcessParameter' && parts.length >= 2) {
    // "FDM.SUPPORT_COST_FACTOR": the family, then the parameter itself.
    const [family, ...rest] = parts;
    return { item: `${family} · ${humanize(rest.join('.'))}`, field, rawField };
  }
  if (identity === 2 && parts.length >= 2) {
    const [first, ...rest] = parts;
    return { item: `${first} · ${change.scope === 'DfmRule' ? humanize(rest.join('.')) : rest.join('.')}`, field, rawField };
  }
  return { item: parts.join('.'), field, rawField };
}

/**
 * A recorded value as staff should read it. Never shows raw JSON keys or ids:
 * a value stored under an `…Id` field is shown by its name from `names`.
 */
export function formatValue(value: unknown, names: Record<string, string> = {}, field?: string | null): string {
  if (value === null || value === undefined || value === '') return '—';
  if (field && /Id$/.test(field) && typeof value === 'string') return names[value] ?? 'Unknown';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value.toLocaleString('en-IN', { maximumFractionDigits: 4 }) : String(value);
  }
  if (Array.isArray(value)) return value.length ? value.map((v) => formatValue(v, names)).join(', ') : '—';
  if (typeof value === 'object') {
    const shown = Object.entries(value as Record<string, unknown>).filter(
      ([, v]) => v !== null && v !== undefined && v !== '',
    );
    return shown.length ? shown.map(([k, v]) => `${fieldLabel(k)}: ${formatValue(v, names, k)}`).join(' · ') : '—';
  }
  return String(value);
}

/** "16 Dec 2026, 10:42" in India time, whatever the browser's zone. */
export function formatWhen(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('en-GB', {
    timeZone: 'Asia/Kolkata',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}

function nextDay(day: string): string {
  const d = new Date(`${day}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + 1);
  return d.toISOString().slice(0, 10);
}

/**
 * Date-input days (YYYY-MM-DD, read as India days) → the API's from/to:
 * from = start of the first day, to = start of the day after the last, so
 * both picked days are included in full.
 */
export function istDayRange(fromDay?: string, toDay?: string): { from?: string; to?: string } {
  const out: { from?: string; to?: string } = {};
  if (fromDay) out.from = `${fromDay}T00:00:00+05:30`;
  if (toDay) out.to = `${nextDay(toDay)}T00:00:00+05:30`;
  return out;
}

export interface ChangeHistoryFilters {
  scope?: string;
  fromDay?: string;
  toDay?: string;
}

export function auditQueryString(filters: ChangeHistoryFilters, before: string | null, limit = 50): string {
  const params = new URLSearchParams();
  params.set('limit', String(limit));
  if (filters.scope) params.set('scope', filters.scope);
  const { from, to } = istDayRange(filters.fromDay, filters.toDay);
  if (from) params.set('from', from);
  if (to) params.set('to', to);
  if (before) params.set('before', before);
  return params.toString();
}
