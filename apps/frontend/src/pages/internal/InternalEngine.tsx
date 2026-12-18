import { useEffect, useMemo, useState } from 'react';
import axios from 'axios';
import { Gauge, Layers, Check, Loader2, Plus, X, Trash2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useStaffAuthStore } from '@/store/authStore';
import { useAdminStore } from '@/store/adminStore';
import { useMaterialsQuery, useProcessesQuery, useInvalidateReferenceData } from '@/hooks/useReferenceData';
import { PROCESS_FAMILIES, processFamilyLabel } from '@/config/processFamilies';
import type { ProcessOption } from '@/types/internal';
import { extractErrorMessage } from '@/lib/api';
import { normalizeNumericInput } from '@/lib/money';
import { toast } from '@/hooks/use-toast';

// Same default as lib/api.ts: the backend mounts these under /api (#557).
const API_BASE_URL = import.meta.env.VITE_API_URL || '/api';
export const ENGINE_API_BASE = `${API_BASE_URL}/internal/engine`;
const engineApi = axios.create({ baseURL: ENGINE_API_BASE });
engineApi.interceptors.request.use((config) => {
  const token = useStaffAuthStore.getState().token;
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

// ── Types (mirror backend rows) ─────────────────────────────────────────────
interface EngineSetting {
  id: string; key: string; value: number; unit?: string | null;
  minValue?: number | null; maxValue?: number | null; description: string;
}
interface ProcessParameter {
  id: string; processFamily: string | null; processId?: string | null; key: string; value: number;
  unit?: string | null; minValue?: number | null; maxValue?: number | null; description: string;
}
interface DfmRule {
  id: string; processFamily: string | null; processId?: string | null; check: string; threshold?: number | null;
  severity: string; action: string; isActive: boolean;
  materialId?: string | null; material?: { id: string; name: string } | null;
}
interface Charge {
  id: string; name: string; processFamily: string | null; processId?: string | null; trigger: string;
  chargeType: string; amount: number; description?: string | null; isActive: boolean;
}

type SaveState = 'idle' | 'saving' | 'saved' | 'error';

// ── Editable numeric cell with range validation + save feedback ─────────────
export function ValueCell({
  value, min, max, onSave,
}: { value: number; min?: number | null; max?: number | null; onSave: (v: number) => Promise<void> }) {
  const normalizedValue = normalizeNumericInput(value);
  const normalizedNum = parseFloat(normalizedValue);
  const [draft, setDraft] = useState(normalizedValue);
  const [state, setState] = useState<SaveState>('idle');
  useEffect(() => { setDraft(normalizedValue); }, [normalizedValue]);

  const parsed = parseFloat(draft);
  const outOfRange =
    !Number.isNaN(parsed) &&
    ((min != null && parsed < min) || (max != null && parsed > max));
  const dirty = !Number.isNaN(parsed) && parsed !== normalizedNum;

  const commit = async () => {
    if (!dirty || outOfRange || Number.isNaN(parsed)) return;
    setState('saving');
    try {
      await onSave(parsed);
      setState('saved');
      setTimeout(() => setState('idle'), 1200);
    } catch {
      setState('error');
    }
  };

  return (
    <div className="flex items-center gap-2">
      <input
        type="number"
        step="any"
        value={draft}
        onChange={(e) => { setDraft(e.target.value); setState('idle'); }}
        onBlur={commit}
        onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
        className={cn(
          'input-field w-28 font-mono text-sm',
          outOfRange && 'border-destructive text-destructive',
          state === 'error' && 'border-destructive',
        )}
      />
      {state === 'saving' && <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />}
      {state === 'saved' && <Check className="h-4 w-4 text-emerald-400" />}
      {outOfRange && (
        <span className="text-xs text-destructive whitespace-nowrap">
          {min != null && max != null ? `${min}–${max}` : min != null ? `≥ ${min}` : `≤ ${max}`}
        </span>
      )}
    </div>
  );
}

// ── Editable text cell (name/description) with save-on-blur ─────────────────
function TextCell({ value, onSave, className }: { value: string; onSave: (v: string) => Promise<void>; className?: string }) {
  const [draft, setDraft] = useState(value);
  const [state, setState] = useState<SaveState>('idle');
  useEffect(() => { setDraft(value); }, [value]);

  const commit = async () => {
    if (draft === value || !draft.trim()) { setDraft(value); return; }
    setState('saving');
    try {
      await onSave(draft.trim());
      setState('saved');
      setTimeout(() => setState('idle'), 1200);
    } catch {
      setState('error');
    }
  };

  return (
    <div className="flex items-center gap-2">
      <input
        type="text"
        value={draft}
        onChange={(e) => { setDraft(e.target.value); setState('idle'); }}
        onBlur={commit}
        onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
        className={cn('input-field text-sm', state === 'error' && 'border-destructive', className)}
      />
      {state === 'saving' && <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground shrink-0" />}
      {state === 'saved' && <Check className="h-3.5 w-3.5 text-emerald-400 shrink-0" />}
    </div>
  );
}

// ── Small reusable table shells ─────────────────────────────────────────────
function SectionCard({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) {
  return (
    <div className="space-y-2">
      <div>
        <h3 className="text-sm font-semibold text-foreground">{title}</h3>
        {note && <p className="text-xs text-muted-foreground mt-0.5 max-w-2xl">{note}</p>}
      </div>
      <div className="card-industrial overflow-hidden">{children}</div>
    </div>
  );
}

// A row's scope relative to the process tab it's shown under: global (every
// process everywhere), family-wide (every process of this family), or
// scoped to this exact Process row.
function ScopeBadge({ processFamily, processId }: { processFamily: string | null; processId?: string | null }) {
  if (processId) {
    return (
      <span
        title="Applies only to this process — other processes in the same family are unaffected"
        className="px-2 py-0.5 rounded-full text-[10px] font-medium border border-primary/40 text-primary bg-primary/10 whitespace-nowrap"
      >
        this process
      </span>
    );
  }
  if (processFamily == null) {
    return (
      <span
        title="Applies to every process — editing here changes it everywhere"
        className="px-2 py-0.5 rounded-full text-[10px] font-medium border border-amber-500/40 text-amber-700 dark:text-amber-500 bg-amber-500/10 whitespace-nowrap"
      >
        all processes
      </span>
    );
  }
  return (
    <span
      title="Applies to every process in this family (the default unless a process-specific override exists)"
      className="px-2 py-0.5 rounded-full text-[10px] font-medium border border-border text-muted-foreground bg-muted/40 whitespace-nowrap"
    >
      family-wide
    </span>
  );
}

// FDM has no ProcessParameter rows by design — its time/mass come from the
// real slicer, not fixed parameters. These 4 EngineSetting keys are its only
// process-specific fallbacks (verified against pricing_engine.py: each is
// read exclusively in the FDM code path, never by process_models.py).
const FDM_ONLY_SETTING_KEYS = new Set([
  'support_cost_factor',
  'default_printer_cost_per_hour',
  'default_rate_per_gram',
  'default_density',
]);

type TopTab = 'global' | string; // 'global' or a real Process.id

export default function InternalEngine() {
  // materials is read-only here (DFM rule material dropdown) — pure win,
  // migrated to useReferenceData.ts. processes is both displayed AND
  // mutated (add/rename/delete/re-family) throughout this file, so its
  // migration keeps the adminStore.ts mutations (the real network calls)
  // but reads from the react-query cache and calls invalidateProcesses()
  // after every mutation below, so the tab list/identity panel reflect the
  // write instead of the two sources drifting apart.
  const { data: processes = [] } = useProcessesQuery();
  const { data: materials = [] } = useMaterialsQuery();
  const { invalidateProcesses } = useInvalidateReferenceData();
  const addProcess = useAdminStore((s) => s.addProcess);
  const updateProcess = useAdminStore((s) => s.updateProcess);
  const deleteProcess = useAdminStore((s) => s.deleteProcess);

  const [tab, setTab] = useState<TopTab>('global');
  const [settings, setSettings] = useState<EngineSetting[]>([]);
  const [parameters, setParameters] = useState<ProcessParameter[]>([]);
  const [rules, setRules] = useState<DfmRule[]>([]);
  const [charges, setCharges] = useState<Charge[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [backtestId, setBacktestId] = useState('');
  const [backtestResult, setBacktestResult] = useState<any>(null);
  const [backtestLoading, setBacktestLoading] = useState(false);
  const [backtestError, setBacktestError] = useState<string | null>(null);

  const runBacktest = async () => {
    if (!backtestId.trim()) return;
    setBacktestLoading(true);
    setBacktestError(null);
    setBacktestResult(null);
    try {
      const res = await engineApi.post('/backtest', { orderItemId: backtestId.trim() });
      setBacktestResult(res.data);
    } catch (err: any) {
      setBacktestError(extractErrorMessage(err, 'Failed to run backtest'));
    } finally {
      setBacktestLoading(false);
    }
  };



  const load = async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const [s, p, r, c] = await Promise.all([
        engineApi.get('/settings'),
        engineApi.get('/process-parameters'),
        engineApi.get('/dfm-rules'),
        engineApi.get('/charges'),
      ]);
      setSettings(s.data.settings || []);
      setParameters(p.data.parameters || []);
      setRules(r.data.rules || []);
      setCharges(c.data.charges || []);
    } catch (err: any) {
      setLoadError(extractErrorMessage(err, 'Failed to load engine configuration'));
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { load(); }, []);

  // Default to the first real process once processes have loaded, instead of
  // sitting on Global Settings forever if the tab was never touched.
  useEffect(() => {
    if (tab === 'global' && processes.length > 0) setTab(processes[0].id);
  }, [processes.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const activeProcess: ProcessOption | undefined = useMemo(
    () => processes.find((p) => p.id === tab),
    [processes, tab],
  );

  const globalSettings = useMemo(
    () => settings.filter((s) => !FDM_ONLY_SETTING_KEYS.has(s.key)),
    [settings],
  );
  const fdmSettings = useMemo(
    () => settings.filter((s) => FDM_ONLY_SETTING_KEYS.has(s.key)),
    [settings],
  );

  // A row is visible under a process tab if it's global (family null),
  // family-wide for this process's family, or scoped to this exact process.
  // Deliberately excludes rows scoped to a DIFFERENT process in the same
  // family — those only show under their own tab. Mirrors config.py's
  // dfm_rules_for/process_params_for precedence (see Phase B).
  const paramsFor = (proc: ProcessOption) =>
    parameters.filter((p) => p.processFamily === proc.family && (p.processId == null || p.processId === proc.id));
  const rulesFor = (proc: ProcessOption) =>
    rules.filter((r) => (r.processFamily === proc.family || r.processFamily == null) && (r.processId == null || r.processId === proc.id));
  const chargesFor = (proc: ProcessOption) =>
    charges.filter((c) => (c.processFamily === proc.family || c.processFamily == null) && (c.processId == null || c.processId === proc.id));

  // ── Add-process form ───────────────────────────────────────────────────
  const [addingProcess, setAddingProcess] = useState(false);
  const [newProcess, setNewProcess] = useState({ name: '', family: PROCESS_FAMILIES[0].value, baseMultiplier: '1.0' });
  const [addProcessError, setAddProcessError] = useState<string | null>(null);
  const [addProcessSaving, setAddProcessSaving] = useState(false);

  const submitNewProcess = async () => {
    if (!newProcess.name.trim()) {
      setAddProcessError('Process name is required.');
      return;
    }
    setAddProcessSaving(true);
    setAddProcessError(null);
    let created: ProcessOption;
    try {
      created = await addProcess({
        name: newProcess.name.trim(),
        family: newProcess.family,
        baseMultiplier: parseFloat(newProcess.baseMultiplier) || 1.0,
        isActive: true,
      });
    } catch (err) {
      setAddProcessError(extractErrorMessage(err, 'Could not create process.'));
      return;
    } finally {
      setAddProcessSaving(false);
    }
    invalidateProcesses();
    setAddingProcess(false);
    setNewProcess({ name: '', family: PROCESS_FAMILIES[0].value, baseMultiplier: '1.0' });
    setTab(created.id);
  };

  const handleDeleteProcess = async (proc: ProcessOption) => {
    if (!confirm(`Delete process "${proc.name}"? This cannot be undone.`)) return;
    try {
      await deleteProcess(proc.id);
    } catch (err: any) {
      toast({
        title: 'Failed to delete process',
        description: extractErrorMessage(err, 'Could not delete the process.'),
        variant: 'destructive',
      });
      return;
    }
    invalidateProcesses();
    if (tab === proc.id) setTab('global');
  };

  // Family select + Active checkbox: the store rejects on a failed PATCH and
  // leaves the cached process untouched, so the controlled inputs snap back
  // to the saved value; this tells staff why (#583). The name/multiplier
  // cells don't use this: TextCell/ValueCell already catch and show an error.
  const toggleProcessField = async (id: string, updates: Pick<Partial<ProcessOption>, 'family' | 'isActive'>) => {
    try {
      await updateProcess(id, updates);
      invalidateProcesses();
    } catch (err: any) {
      toast({
        title: 'Failed to update process',
        description: extractErrorMessage(err, 'Could not save the process change.'),
        variant: 'destructive',
      });
    }
  };

  // ── Add-parameter form ─────────────────────────────────────────────────
  const [addingParamFor, setAddingParamFor] = useState<string | null>(null);
  const [newParam, setNewParam] = useState({ key: '', value: '', unit: '', description: '', thisProcessOnly: false });
  const [addParamError, setAddParamError] = useState<string | null>(null);
  const [addingParamSaving, setAddingParamSaving] = useState(false);

  const submitNewParam = async (proc: ProcessOption) => {
    if (!newParam.key.trim() || !newParam.value.trim()) {
      setAddParamError('Key and value are required.');
      return;
    }
    setAddingParamSaving(true);
    setAddParamError(null);
    try {
      const res = await engineApi.post('/process-parameters', {
        processFamily: proc.family,
        processId: newParam.thisProcessOnly ? proc.id : null,
        key: newParam.key.trim(),
        value: parseFloat(newParam.value),
        unit: newParam.unit || null,
        description: newParam.description || `${newParam.key.trim()} (added via admin)`,
      });
      setParameters((prev) => [...prev, res.data.parameter]);
      setAddingParamFor(null);
      setNewParam({ key: '', value: '', unit: '', description: '', thisProcessOnly: false });
    } catch (err: any) {
      setAddParamError(extractErrorMessage(err, 'Failed to create parameter.'));
    } finally {
      setAddingParamSaving(false);
    }
  };

  // ── Add-rule form (creates a material-specific or material-agnostic rule
  // for the currently-viewed process, family-wide or process-scoped) ──────
  const [addingRuleFor, setAddingRuleFor] = useState<string | null>(null);
  const [newRule, setNewRule] = useState({ check: '', threshold: '', severity: 'warning', action: 'warn', materialId: '', thisProcessOnly: false });
  const [addRuleError, setAddRuleError] = useState<string | null>(null);
  const [addingRuleSaving, setAddingRuleSaving] = useState(false);

  const submitNewRule = async (proc: ProcessOption) => {
    if (!newRule.check.trim()) {
      setAddRuleError('Check name is required (e.g. thin_wall, overhang).');
      return;
    }
    setAddingRuleSaving(true);
    setAddRuleError(null);
    try {
      const res = await engineApi.post('/dfm-rules', {
        processFamily: proc.family,
        processId: newRule.thisProcessOnly ? proc.id : null,
        check: newRule.check.trim(),
        threshold: newRule.threshold ? parseFloat(newRule.threshold) : null,
        severity: newRule.severity,
        action: newRule.action,
        materialId: newRule.materialId || null,
      });
      setRules((prev) => [...prev, res.data.rule]);
      setAddingRuleFor(null);
      setNewRule({ check: '', threshold: '', severity: 'warning', action: 'warn', materialId: '', thisProcessOnly: false });
    } catch (err: any) {
      setAddRuleError(extractErrorMessage(err, 'Failed to create rule.'));
    } finally {
      setAddingRuleSaving(false);
    }
  };

  // ── Add-charge form ─────────────────────────────────────────────────────
  const [addingChargeFor, setAddingChargeFor] = useState<string | null>(null);
  const [newCharge, setNewCharge] = useState({ name: '', trigger: 'manual', chargeType: 'flat', amount: '', thisProcessOnly: false });
  const [addChargeError, setAddChargeError] = useState<string | null>(null);
  const [addingChargeSaving, setAddingChargeSaving] = useState(false);

  const submitNewCharge = async (proc: ProcessOption) => {
    if (!newCharge.name.trim() || !newCharge.amount.trim()) {
      setAddChargeError('Name and amount are required.');
      return;
    }
    setAddingChargeSaving(true);
    setAddChargeError(null);
    try {
      const res = await engineApi.post('/charges', {
        name: newCharge.name.trim(),
        processFamily: proc.family,
        processId: newCharge.thisProcessOnly ? proc.id : null,
        trigger: newCharge.trigger,
        chargeType: newCharge.chargeType,
        amount: parseFloat(newCharge.amount),
      });
      setCharges((prev) => [...prev, res.data.charge]);
      setAddingChargeFor(null);
      setNewCharge({ name: '', trigger: 'manual', chargeType: 'flat', amount: '', thisProcessOnly: false });
    } catch (err: any) {
      setAddChargeError(extractErrorMessage(err, 'Failed to create charge.'));
    } finally {
      setAddingChargeSaving(false);
    }
  };

  const patchRule = async (id: string, patch: Partial<Pick<DfmRule, 'action' | 'isActive'>>) => {
    try {
      await engineApi.patch(`/dfm-rules/${id}`, patch);
      setRules((prev) => prev.map((x) => (x.id === id ? { ...x, ...patch } : x)));
    } catch (err: any) {
      toast({
        title: 'Failed to update DFM rule',
        description: extractErrorMessage(err, 'Could not save DFM rule change.'),
        variant: 'destructive',
      });
    }
  };

  const patchChargeActive = async (id: string, isActive: boolean) => {
    try {
      await engineApi.patch(`/charges/${id}`, { isActive });
      setCharges((prev) => prev.map((x) => (x.id === id ? { ...x, isActive } : x)));
    } catch (err: any) {
      toast({
        title: 'Failed to update charge',
        description: extractErrorMessage(err, 'Could not save charge status.'),
        variant: 'destructive',
      });
    }
  };

  const topTabs: { id: TopTab; label: string; icon: any; inactive?: boolean }[] = [
    { id: 'global', label: 'Global Settings', icon: Gauge },
    ...processes.map((p) => ({ id: p.id, label: p.name, icon: Layers, inactive: !p.isActive })),
  ];

  return (
    <div className="space-y-6 animate-fade-in">
      <div>
        <h1 className="text-2xl font-bold text-foreground">Pricing Engine</h1>
        <p className="text-muted-foreground text-sm mt-1">
          Every value here feeds the live quote calculation — changes apply to the next quote, no deploy needed.
          Pick a process to see everything that affects its price in one place, including the process's own
          identity (name, family, base multiplier); business rules that apply everywhere (margin, shipping,
          precision) live under Global Settings.
        </p>
      </div>

      {/* Tabs */}
      <div className="flex items-center gap-1 border-b border-border overflow-x-auto">
        {topTabs.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={cn(
              'flex items-center gap-2 px-4 py-2.5 text-sm font-medium border-b-2 -mb-px transition-colors whitespace-nowrap',
              tab === t.id
                ? 'border-primary text-primary'
                : 'border-transparent text-muted-foreground hover:text-foreground',
              t.inactive && 'opacity-50',
            )}
          >
            <t.icon className="h-4 w-4" />
            {t.label}
          </button>
        ))}
        <button
          onClick={() => setAddingProcess(true)}
          title="Add a new process"
          className="flex items-center gap-1.5 px-3 py-2.5 text-sm font-medium text-primary hover:bg-muted/30 transition-colors whitespace-nowrap"
        >
          <Plus className="h-4 w-4" />
          Add Process
        </button>
      </div>

      {addingProcess && (
        <div className="card-industrial p-4 space-y-3 bg-muted/20">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <input
              placeholder="Process name (e.g. SLA Standard)"
              value={newProcess.name}
              onChange={(e) => setNewProcess((p) => ({ ...p, name: e.target.value }))}
              className="input-field text-sm"
            />
            <select
              value={newProcess.family}
              onChange={(e) => setNewProcess((p) => ({ ...p, family: e.target.value }))}
              className="input-field text-sm"
            >
              {PROCESS_FAMILIES.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
            </select>
            <input
              placeholder="Base multiplier"
              type="number" step="0.1"
              value={newProcess.baseMultiplier}
              onChange={(e) => setNewProcess((p) => ({ ...p, baseMultiplier: e.target.value }))}
              className="input-field text-sm"
            />
          </div>
          {addProcessError && <p className="text-xs text-destructive">{addProcessError}</p>}
          <div className="flex gap-2">
            <button onClick={submitNewProcess} disabled={addProcessSaving} className="btn-primary text-sm py-1.5 px-3">
              {addProcessSaving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
              Create process
            </button>
            <button
              onClick={() => { setAddingProcess(false); setAddProcessError(null); }}
              className="btn-secondary text-sm py-1.5 px-3"
            >
              <X className="h-3.5 w-3.5" />
              Cancel
            </button>
          </div>
        </div>
      )}

      {loading && (
        <div className="flex items-center gap-2 text-muted-foreground py-12 justify-center">
          <Loader2 className="h-5 w-5 animate-spin" /> Loading engine configuration…
        </div>
      )}
      {loadError && (
        <div className="rounded-lg border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm text-destructive">
          {loadError}
        </div>
      )}

      {/* ── Global settings ── */}
      {!loading && tab === 'global' && (
        <SectionCard
          title="Global settings"
          note="Applied identically to every process — margin, shipping, minimum price, and the precision multiplier."
        >
          <table className="w-full">
            <thead>
              <tr className="border-b border-border bg-muted/50 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                <th className="px-6 py-3">Setting</th>
                <th className="px-6 py-3">Value</th>
                <th className="px-6 py-3">Unit</th>
                <th className="px-6 py-3">Description</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {globalSettings.map((s) => (
                <tr key={s.id} className="hover:bg-muted/30">
                  <td className="px-6 py-3 font-mono text-sm text-foreground">{s.key}</td>
                  <td className="px-6 py-3">
                    <ValueCell
                      value={s.value} min={s.minValue} max={s.maxValue}
                      onSave={async (v) => {
                        await engineApi.patch(`/settings/${s.key}`, { value: v });
                        setSettings((prev) => prev.map((x) => (x.id === s.id ? { ...x, value: v } : x)));
                      }}
                    />
                  </td>
                  <td className="px-6 py-3 text-sm text-muted-foreground">{s.unit || '—'}</td>
                  <td className="px-6 py-3 text-sm text-muted-foreground max-w-md">{s.description}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </SectionCard>
      )}

      {/* ── Per-process view: identity + parameters + DFM rules + charges ── */}
      {!loading && tab !== 'global' && activeProcess && (
        <div className="space-y-6">
          <SectionCard title="Process" note="This process's own identity — renaming it or changing its family/multiplier affects every quote that resolves to it.">
            <div className="p-4 flex flex-wrap items-center gap-x-8 gap-y-3">
              <div className="flex items-center gap-2">
                <span className="text-xs text-muted-foreground uppercase tracking-wider">Name</span>
                <TextCell
                  value={activeProcess.name}
                  className="w-48"
                  onSave={async (name) => { await updateProcess(activeProcess.id, { name }); invalidateProcesses(); }}
                />
              </div>
              <div className="flex items-center gap-2">
                <span className="text-xs text-muted-foreground uppercase tracking-wider">Family</span>
                <select
                  aria-label="Process family"
                  value={activeProcess.family}
                  onChange={(e) => toggleProcessField(activeProcess.id, { family: e.target.value })}
                  className="input-field text-sm py-1.5"
                >
                  {PROCESS_FAMILIES.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
                </select>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-xs text-muted-foreground uppercase tracking-wider">Base multiplier</span>
                <ValueCell
                  value={activeProcess.baseMultiplier} min={0}
                  onSave={async (v) => { await updateProcess(activeProcess.id, { baseMultiplier: v }); invalidateProcesses(); }}
                />
              </div>
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  aria-label="Process active"
                  checked={activeProcess.isActive}
                  onChange={(e) => toggleProcessField(activeProcess.id, { isActive: e.target.checked })}
                  className="h-4 w-4 accent-primary"
                />
                <span className="text-sm text-foreground">Active</span>
              </label>
              <button
                onClick={() => handleDeleteProcess(activeProcess)}
                className="ml-auto flex items-center gap-1.5 text-sm text-destructive hover:underline"
              >
                <Trash2 className="h-3.5 w-3.5" />
                Delete process
              </button>
            </div>
          </SectionCard>

          {activeProcess.family === 'fdm' ? (
            <SectionCard
              title="Parameters"
              note="FDM prices from a real CuraEngine slice — time and mass are measured, not estimated. These are its only fixed fallbacks (used when a machine/material record is missing a value)."
            >
              <table className="w-full">
                <thead>
                  <tr className="border-b border-border bg-muted/50 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                    <th className="px-6 py-3">Parameter</th>
                    <th className="px-6 py-3">Value</th>
                    <th className="px-6 py-3">Unit</th>
                    <th className="px-6 py-3">Description</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {fdmSettings.map((s) => (
                    <tr key={s.id} className="hover:bg-muted/30">
                      <td className="px-6 py-3 font-mono text-sm text-foreground">{s.key}</td>
                      <td className="px-6 py-3">
                        <ValueCell
                          value={s.value} min={s.minValue} max={s.maxValue}
                          onSave={async (v) => {
                            await engineApi.patch(`/settings/${s.key}`, { value: v });
                            setSettings((prev) => prev.map((x) => (x.id === s.id ? { ...x, value: v } : x)));
                          }}
                        />
                      </td>
                      <td className="px-6 py-3 text-sm text-muted-foreground">{s.unit || '—'}</td>
                      <td className="px-6 py-3 text-sm text-muted-foreground max-w-md">{s.description}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </SectionCard>
          ) : (
            <SectionCard
              title="Parameters"
              note="First-principles cost model for this process (no slicer exists for it). Family-wide rows apply to every process of this family; a process-scoped row overrides the family-wide value for this process only."
            >
              <table className="w-full">
                <thead>
                  <tr className="border-b border-border bg-muted/50 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                    <th className="px-6 py-3">Parameter</th>
                    <th className="px-6 py-3">Value</th>
                    <th className="px-6 py-3">Unit</th>
                    <th className="px-6 py-3">Scope</th>
                    <th className="px-6 py-3">Description</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {paramsFor(activeProcess).map((p) => (
                    <tr key={p.id} className="hover:bg-muted/30">
                      <td className="px-6 py-3 font-mono text-sm text-foreground">{p.key}</td>
                      <td className="px-6 py-3">
                        <ValueCell
                          value={p.value} min={p.minValue} max={p.maxValue}
                          onSave={async (v) => {
                            await engineApi.patch(`/process-parameters/${p.id}`, { value: v });
                            setParameters((prev) => prev.map((x) => (x.id === p.id ? { ...x, value: v } : x)));
                          }}
                        />
                      </td>
                      <td className="px-6 py-3 text-sm text-muted-foreground">{p.unit || '—'}</td>
                      <td className="px-6 py-3"><ScopeBadge processFamily={p.processFamily} processId={p.processId} /></td>
                      <td className="px-6 py-3 text-sm text-muted-foreground max-w-md">{p.description}</td>
                    </tr>
                  ))}
                  {paramsFor(activeProcess).length === 0 && (
                    <tr><td colSpan={5} className="px-6 py-6 text-center text-sm text-muted-foreground">No parameters configured for this process yet.</td></tr>
                  )}
                </tbody>
              </table>

              {addingParamFor === activeProcess.id ? (
                <div className="p-4 border-t border-border space-y-3 bg-muted/20">
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                    <input
                      placeholder="key (e.g. machine_cost_per_hour)"
                      value={newParam.key}
                      onChange={(e) => setNewParam((p) => ({ ...p, key: e.target.value }))}
                      className="input-field text-sm"
                    />
                    <input
                      placeholder="value" type="number" step="any"
                      value={newParam.value}
                      onChange={(e) => setNewParam((p) => ({ ...p, value: e.target.value }))}
                      className="input-field text-sm"
                    />
                    <input
                      placeholder="unit (optional)"
                      value={newParam.unit}
                      onChange={(e) => setNewParam((p) => ({ ...p, unit: e.target.value }))}
                      className="input-field text-sm"
                    />
                    <input
                      placeholder="description"
                      value={newParam.description}
                      onChange={(e) => setNewParam((p) => ({ ...p, description: e.target.value }))}
                      className="input-field text-sm"
                    />
                  </div>
                  <label className="flex items-center gap-2 text-sm text-foreground cursor-pointer">
                    <input
                      type="checkbox"
                      checked={newParam.thisProcessOnly}
                      onChange={(e) => setNewParam((p) => ({ ...p, thisProcessOnly: e.target.checked }))}
                      className="h-4 w-4 accent-primary"
                    />
                    Apply to this process only (unchecked = whole {processFamilyLabel(activeProcess.family)} family)
                  </label>
                  {addParamError && <p className="text-xs text-destructive">{addParamError}</p>}
                  <div className="flex gap-2">
                    <button onClick={() => submitNewParam(activeProcess)} disabled={addingParamSaving} className="btn-primary text-sm py-1.5 px-3">
                      {addingParamSaving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
                      Save parameter
                    </button>
                    <button
                      onClick={() => { setAddingParamFor(null); setAddParamError(null); }}
                      className="btn-secondary text-sm py-1.5 px-3"
                    >
                      <X className="h-3.5 w-3.5" />
                      Cancel
                    </button>
                  </div>
                </div>
              ) : (
                <button
                  onClick={() => setAddingParamFor(activeProcess.id)}
                  className="w-full flex items-center justify-center gap-2 p-3 border-t border-border text-sm text-primary hover:bg-muted/30 transition-colors"
                >
                  <Plus className="h-3.5 w-3.5" />
                  Add parameter for this process
                </button>
              )}
            </SectionCard>
          )}

          <SectionCard title="DFM rules" note="Manufacturability checks for this process, plus any rule that applies to all processes (badged below). A check can have a family-wide default, a process-specific override, a material-specific override, or both — the most specific one wins.">
            <table className="w-full">
              <thead>
                <tr className="border-b border-border bg-muted/50 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                  <th className="px-6 py-3">Check</th>
                  <th className="px-6 py-3">Material</th>
                  <th className="px-6 py-3">Threshold</th>
                  <th className="px-6 py-3">Action</th>
                  <th className="px-6 py-3">Scope</th>
                  <th className="px-6 py-3">Active</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {rulesFor(activeProcess).map((r) => (
                  <tr key={r.id} className={cn('hover:bg-muted/30', !r.isActive && 'opacity-50')}>
                    <td className="px-6 py-3 font-mono text-sm text-foreground">{r.check}</td>
                    <td className="px-6 py-3">
                      {r.material ? (
                        <span className="text-sm text-foreground">{r.material.name}</span>
                      ) : (
                        <span className="text-xs text-muted-foreground italic">All materials</span>
                      )}
                    </td>
                    <td className="px-6 py-3">
                      {r.threshold != null ? (
                        <ValueCell
                          value={r.threshold}
                          onSave={async (v) => {
                            await engineApi.patch(`/dfm-rules/${r.id}`, { threshold: v });
                            setRules((prev) => prev.map((x) => (x.id === r.id ? { ...x, threshold: v } : x)));
                          }}
                        />
                      ) : (
                        <span className="text-sm text-muted-foreground">—</span>
                      )}
                    </td>
                    <td className="px-6 py-3">
                      <select
                        aria-label={`Action for ${r.check}`}
                        value={r.action}
                        onChange={(e) => patchRule(r.id, { action: e.target.value })}
                        className="input-field text-sm py-1.5"
                      >
                        {['pass', 'warn', 'surcharge', 'consult', 'block'].map((a) => (
                          <option key={a} value={a}>{a}</option>
                        ))}
                      </select>
                    </td>
                    <td className="px-6 py-3"><ScopeBadge processFamily={r.processFamily} processId={r.processId} /></td>
                    <td className="px-6 py-3">
                      <input
                        type="checkbox"
                        aria-label={`Active for ${r.check}`}
                        checked={r.isActive}
                        onChange={(e) => patchRule(r.id, { isActive: e.target.checked })}
                        className="h-4 w-4 accent-primary"
                      />
                    </td>
                  </tr>
                ))}
                {rulesFor(activeProcess).length === 0 && (
                  <tr><td colSpan={6} className="px-6 py-6 text-center text-sm text-muted-foreground">No DFM rules for this process yet.</td></tr>
                )}
              </tbody>
            </table>

            {addingRuleFor === activeProcess.id ? (
              <div className="p-4 border-t border-border space-y-3 bg-muted/20">
                <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                  <input
                    placeholder="check (e.g. thin_wall)"
                    value={newRule.check}
                    onChange={(e) => setNewRule((p) => ({ ...p, check: e.target.value }))}
                    className="input-field text-sm"
                  />
                  <input
                    placeholder="threshold (optional)"
                    type="number" step="any"
                    value={newRule.threshold}
                    onChange={(e) => setNewRule((p) => ({ ...p, threshold: e.target.value }))}
                    className="input-field text-sm"
                  />
                  <select
                    value={newRule.severity}
                    onChange={(e) => setNewRule((p) => ({ ...p, severity: e.target.value }))}
                    className="input-field text-sm"
                  >
                    {['info', 'warning', 'critical'].map((s) => <option key={s} value={s}>{s}</option>)}
                  </select>
                  <select
                    value={newRule.action}
                    onChange={(e) => setNewRule((p) => ({ ...p, action: e.target.value }))}
                    className="input-field text-sm"
                  >
                    {['pass', 'warn', 'surcharge', 'consult', 'block'].map((a) => <option key={a} value={a}>{a}</option>)}
                  </select>
                  <select
                    value={newRule.materialId}
                    onChange={(e) => setNewRule((p) => ({ ...p, materialId: e.target.value }))}
                    className="input-field text-sm"
                  >
                    <option value="">All materials</option>
                    {materials.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                  </select>
                </div>
                <label className="flex items-center gap-2 text-sm text-foreground cursor-pointer">
                  <input
                    type="checkbox"
                    checked={newRule.thisProcessOnly}
                    onChange={(e) => setNewRule((p) => ({ ...p, thisProcessOnly: e.target.checked }))}
                    className="h-4 w-4 accent-primary"
                  />
                  Apply to this process only (unchecked = whole {processFamilyLabel(activeProcess.family)} family)
                </label>
                {addRuleError && <p className="text-xs text-destructive">{addRuleError}</p>}
                <div className="flex gap-2">
                  <button
                    onClick={() => submitNewRule(activeProcess)}
                    disabled={addingRuleSaving}
                    className="btn-primary text-sm py-1.5 px-3"
                  >
                    {addingRuleSaving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
                    Save rule
                  </button>
                  <button
                    onClick={() => { setAddingRuleFor(null); setAddRuleError(null); }}
                    className="btn-secondary text-sm py-1.5 px-3"
                  >
                    <X className="h-3.5 w-3.5" />
                    Cancel
                  </button>
                </div>
              </div>
            ) : (
              <button
                onClick={() => setAddingRuleFor(activeProcess.id)}
                className="w-full flex items-center justify-center gap-2 p-3 border-t border-border text-sm text-primary hover:bg-muted/30 transition-colors"
              >
                <Plus className="h-3.5 w-3.5" />
                Add rule for this process
              </button>
            )}

            <p className="px-6 py-3 text-xs text-muted-foreground border-t border-border">
              Actions: <b>warn</b> shows a banner · <b>surcharge</b> adds a charge · <b>consult</b> routes to internal review · <b>block</b> rejects the upload.
              Rule evaluation wiring lands in Phase 2–3; thresholds and actions configured here take effect then.
            </p>
          </SectionCard>

          <SectionCard title="Post-processing charges" note="Charges triggered for this process, plus any that apply to all processes (badged below).">
            <table className="w-full">
              <thead>
                <tr className="border-b border-border bg-muted/50 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                  <th className="px-6 py-3">Charge</th>
                  <th className="px-6 py-3">Trigger</th>
                  <th className="px-6 py-3">Type</th>
                  <th className="px-6 py-3">Amount (₹)</th>
                  <th className="px-6 py-3">Scope</th>
                  <th className="px-6 py-3">Active</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {chargesFor(activeProcess).map((c) => (
                  <tr key={c.id} className={cn('hover:bg-muted/30', !c.isActive && 'opacity-50')}>
                    <td className="px-6 py-3 text-sm font-medium text-foreground">{c.name}</td>
                    <td className="px-6 py-3 font-mono text-xs text-muted-foreground">{c.trigger}</td>
                    <td className="px-6 py-3 font-mono text-xs text-muted-foreground">{c.chargeType}</td>
                    <td className="px-6 py-3">
                      <ValueCell
                        value={c.amount} min={0}
                        onSave={async (v) => {
                          await engineApi.patch(`/charges/${c.id}`, { amount: v });
                          setCharges((prev) => prev.map((x) => (x.id === c.id ? { ...x, amount: v } : x)));
                        }}
                      />
                    </td>
                    <td className="px-6 py-3"><ScopeBadge processFamily={c.processFamily} processId={c.processId} /></td>
                    <td className="px-6 py-3">
                      <input
                        type="checkbox"
                        aria-label={`Active for ${c.name}`}
                        checked={c.isActive}
                        onChange={(e) => patchChargeActive(c.id, e.target.checked)}
                        className="h-4 w-4 accent-primary"
                      />
                    </td>
                  </tr>
                ))}
                {chargesFor(activeProcess).length === 0 && (
                  <tr><td colSpan={6} className="px-6 py-6 text-center text-sm text-muted-foreground">No post-processing charges for this process yet.</td></tr>
                )}
              </tbody>
            </table>

            {addingChargeFor === activeProcess.id ? (
              <div className="p-4 border-t border-border space-y-3 bg-muted/20">
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  <input
                    placeholder="name (e.g. Section joining)"
                    value={newCharge.name}
                    onChange={(e) => setNewCharge((p) => ({ ...p, name: e.target.value }))}
                    className="input-field text-sm"
                  />
                  <select
                    value={newCharge.trigger}
                    onChange={(e) => setNewCharge((p) => ({ ...p, trigger: e.target.value }))}
                    className="input-field text-sm"
                  >
                    {['manual', 'oversize_split', 'dfm_rule'].map((t) => <option key={t} value={t}>{t}</option>)}
                  </select>
                  <select
                    value={newCharge.chargeType}
                    onChange={(e) => setNewCharge((p) => ({ ...p, chargeType: e.target.value }))}
                    className="input-field text-sm"
                  >
                    {['flat', 'per_seam', 'per_cm2', 'per_hour'].map((t) => <option key={t} value={t}>{t}</option>)}
                  </select>
                  <input
                    placeholder="amount (₹)" type="number" step="any" min={0}
                    value={newCharge.amount}
                    onChange={(e) => setNewCharge((p) => ({ ...p, amount: e.target.value }))}
                    className="input-field text-sm"
                  />
                </div>
                <label className="flex items-center gap-2 text-sm text-foreground cursor-pointer">
                  <input
                    type="checkbox"
                    checked={newCharge.thisProcessOnly}
                    onChange={(e) => setNewCharge((p) => ({ ...p, thisProcessOnly: e.target.checked }))}
                    className="h-4 w-4 accent-primary"
                  />
                  Apply to this process only (unchecked = whole {processFamilyLabel(activeProcess.family)} family)
                </label>
                {addChargeError && <p className="text-xs text-destructive">{addChargeError}</p>}
                <div className="flex gap-2">
                  <button onClick={() => submitNewCharge(activeProcess)} disabled={addingChargeSaving} className="btn-primary text-sm py-1.5 px-3">
                    {addingChargeSaving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
                    Save charge
                  </button>
                  <button
                    onClick={() => { setAddingChargeFor(null); setAddChargeError(null); }}
                    className="btn-secondary text-sm py-1.5 px-3"
                  >
                    <X className="h-3.5 w-3.5" />
                    Cancel
                  </button>
                </div>
              </div>
            ) : (
              <button
                onClick={() => setAddingChargeFor(activeProcess.id)}
                className="w-full flex items-center justify-center gap-2 p-3 border-t border-border text-sm text-primary hover:bg-muted/30 transition-colors"
              >
                <Plus className="h-3.5 w-3.5" />
                Add charge for this process
              </button>
            )}
          </SectionCard>
        </div>
      )}

      {/* Back-Test Section (Always visible at bottom) */}
      <div className="mt-8">
        <SectionCard title="Back-Test Validation" note="Enter an order part's id to recalculate its price using the *current live settings* shown above. Useful for tuning parameters before making them official.">
          <div className="p-6 space-y-4">
            <div className="flex gap-2 max-w-md">
              <input
                type="text"
                placeholder="Order part id"
                className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
                value={backtestId}
                onChange={(e) => setBacktestId(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && runBacktest()}
              />
              <button
                className="inline-flex items-center justify-center rounded-md text-sm font-medium bg-primary text-primary-foreground hover:bg-primary/90 h-10 px-4 py-2 disabled:opacity-50"
                onClick={runBacktest}
                disabled={backtestLoading || !backtestId.trim()}
              >
                {backtestLoading ? 'Running...' : 'Run Backtest'}
              </button>
            </div>

            {backtestError && (
              <div className="p-3 bg-destructive/10 text-destructive text-sm rounded-md border border-destructive/20">
                {backtestError}
              </div>
            )}

            {backtestResult && (
              <div className="p-4 bg-muted/30 rounded-md border border-border grid grid-cols-3 gap-6">
                <div>
                  <h4 className="text-xs font-semibold text-muted-foreground uppercase tracking-wider mb-2">Original Price</h4>
                  <div className="text-2xl font-mono text-foreground">₹{backtestResult.oldPrice.toFixed(2)}</div>
                </div>
                <div>
                  <h4 className="text-xs font-semibold text-muted-foreground uppercase tracking-wider mb-2">New Calculated Price</h4>
                  <div className="text-2xl font-mono text-primary">₹{backtestResult.newPrice.toFixed(2)}</div>
                </div>
                <div>
                  <h4 className="text-xs font-semibold text-muted-foreground uppercase tracking-wider mb-2">Variance</h4>
                  <div className={cn(
                    "text-2xl font-mono font-medium",
                    backtestResult.newPrice > backtestResult.oldPrice ? "text-green-500" :
                    backtestResult.newPrice < backtestResult.oldPrice ? "text-red-500" : "text-muted-foreground"
                  )}>
                    {backtestResult.newPrice > backtestResult.oldPrice ? '+' : ''}
                    {((backtestResult.newPrice - backtestResult.oldPrice) / (backtestResult.oldPrice || 1) * 100).toFixed(1)}%
                    <span className="text-sm opacity-70 ml-2">
                      (₹{Math.abs(backtestResult.newPrice - backtestResult.oldPrice).toFixed(2)})
                    </span>
                  </div>
                </div>
              </div>
            )}
          </div>
        </SectionCard>
      </div>
    </div>
  );
}
