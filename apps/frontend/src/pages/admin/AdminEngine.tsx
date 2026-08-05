import { useEffect, useMemo, useState } from 'react';
import axios from 'axios';
import { Gauge, Layers, Check, Loader2, Plus, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useAuthStore } from '@/store/authStore';
import { useAdminStore } from '@/store/adminStore';

const API_BASE_URL = import.meta.env.VITE_API_URL || '';
const engineApi = axios.create({ baseURL: `${API_BASE_URL}/admin/engine` });
engineApi.interceptors.request.use((config) => {
  const token = useAuthStore.getState().token;
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

// ── Types (mirror backend rows) ─────────────────────────────────────────────
interface EngineSetting {
  id: string; key: string; value: number; unit?: string | null;
  minValue?: number | null; maxValue?: number | null; description: string;
}
interface ProcessParameter {
  id: string; processFamily: string; key: string; value: number;
  unit?: string | null; minValue?: number | null; maxValue?: number | null; description: string;
}
interface DfmRule {
  id: string; processFamily: string; check: string; threshold?: number | null;
  severity: string; action: string; isActive: boolean;
  materialId?: string | null; material?: { id: string; name: string } | null;
}
interface Charge {
  id: string; name: string; processFamily: string; trigger: string;
  chargeType: string; amount: number; description?: string | null; isActive: boolean;
}

type SaveState = 'idle' | 'saving' | 'saved' | 'error';

// ── Editable numeric cell with range validation + save feedback ─────────────
function ValueCell({
  value, min, max, onSave,
}: { value: number; min?: number | null; max?: number | null; onSave: (v: number) => Promise<void> }) {
  const [draft, setDraft] = useState(String(value));
  const [state, setState] = useState<SaveState>('idle');
  useEffect(() => { setDraft(String(value)); }, [value]);

  const parsed = parseFloat(draft);
  const outOfRange =
    !Number.isNaN(parsed) &&
    ((min != null && parsed < min) || (max != null && parsed > max));
  const dirty = !Number.isNaN(parsed) && parsed !== value;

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

function ScopeBadge({ processFamily }: { processFamily: string }) {
  return processFamily === '*' ? (
    <span
      title="Applies to every process — editing here changes it everywhere"
      className="px-2 py-0.5 rounded-full text-[10px] font-medium border border-amber-500/40 text-amber-500 bg-amber-500/10 whitespace-nowrap"
    >
      all processes
    </span>
  ) : null;
}

// ── Process definitions ─────────────────────────────────────────────────────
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

const PROCESSES: { id: string; label: string }[] = [
  { id: 'fdm', label: 'FDM' },
  { id: 'sla', label: 'SLA' },
  { id: 'dlp', label: 'DLP' },
  { id: 'sls', label: 'SLS' },
  { id: 'mjf', label: 'MJF' },
  { id: 'polyjet', label: 'PolyJet' },
  { id: 'vacuum_casting', label: 'Vacuum Casting' },
];

type TopTab = 'global' | (typeof PROCESSES)[number]['id'];

export default function AdminEngine() {
  const [tab, setTab] = useState<TopTab>('fdm');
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
      setBacktestError(err?.response?.data?.detail || 'Failed to run backtest');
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
      setLoadError(err?.response?.data?.detail || 'Failed to load engine configuration');
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { load(); }, []);

  const globalSettings = useMemo(
    () => settings.filter((s) => !FDM_ONLY_SETTING_KEYS.has(s.key)),
    [settings],
  );
  const fdmSettings = useMemo(
    () => settings.filter((s) => FDM_ONLY_SETTING_KEYS.has(s.key)),
    [settings],
  );

  const rulesFor = (processId: string) =>
    rules.filter((r) => r.processFamily === processId || r.processFamily === '*');
  const chargesFor = (processId: string) =>
    charges.filter((c) => c.processFamily === processId || c.processFamily === '*');

  const materials = useAdminStore((s) => s.materials);

  // ── Add-rule form (creates a material-specific or material-agnostic rule
  // for the currently-viewed process) ──────────────────────────────────────
  const [addingRuleFor, setAddingRuleFor] = useState<string | null>(null);
  const [newRule, setNewRule] = useState({ check: '', threshold: '', severity: 'warning', action: 'warn', materialId: '' });
  const [addRuleError, setAddRuleError] = useState<string | null>(null);
  const [addingRuleSaving, setAddingRuleSaving] = useState(false);

  const submitNewRule = async (processId: string) => {
    if (!newRule.check.trim()) {
      setAddRuleError('Check name is required (e.g. thin_wall, overhang).');
      return;
    }
    setAddingRuleSaving(true);
    setAddRuleError(null);
    try {
      const res = await engineApi.post('/dfm-rules', {
        processFamily: processId,
        check: newRule.check.trim(),
        threshold: newRule.threshold ? parseFloat(newRule.threshold) : null,
        severity: newRule.severity,
        action: newRule.action,
        materialId: newRule.materialId || null,
      });
      setRules((prev) => [...prev, res.data.rule]);
      setAddingRuleFor(null);
      setNewRule({ check: '', threshold: '', severity: 'warning', action: 'warn', materialId: '' });
    } catch (err: any) {
      setAddRuleError(err?.response?.data?.detail || 'Failed to create rule.');
    } finally {
      setAddingRuleSaving(false);
    }
  };

  const topTabs: { id: TopTab; label: string; icon: any }[] = [
    { id: 'global', label: 'Global Settings', icon: Gauge },
    ...PROCESSES.map((p) => ({ id: p.id as TopTab, label: p.label, icon: Layers })),
  ];

  return (
    <div className="space-y-6 animate-fade-in">
      <div>
        <h1 className="text-2xl font-bold text-foreground">Pricing Engine</h1>
        <p className="text-muted-foreground text-sm mt-1">
          Every value here feeds the live quote calculation — changes apply to the next quote, no deploy needed.
          Pick a process to see everything that affects its price in one place; business rules that apply
          everywhere (margin, shipping, precision) live under Global Settings.
        </p>
      </div>

      {/* Tabs */}
      <div className="flex gap-1 border-b border-border overflow-x-auto">
        {topTabs.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={cn(
              'flex items-center gap-2 px-4 py-2.5 text-sm font-medium border-b-2 -mb-px transition-colors whitespace-nowrap',
              tab === t.id
                ? 'border-primary text-primary'
                : 'border-transparent text-muted-foreground hover:text-foreground',
            )}
          >
            <t.icon className="h-4 w-4" />
            {t.label}
          </button>
        ))}
      </div>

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

      {/* ── Per-process view: parameters + DFM rules + charges, all in one place ── */}
      {!loading && tab !== 'global' && (
        <div className="space-y-6">
          {tab === 'fdm' ? (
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
            <SectionCard title="Parameters" note="First-principles cost model for this process (no slicer exists for it).">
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
                  {parameters.filter((p) => p.processFamily === tab).map((p) => (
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
                      <td className="px-6 py-3 text-sm text-muted-foreground max-w-md">{p.description}</td>
                    </tr>
                  ))}
                  {parameters.filter((p) => p.processFamily === tab).length === 0 && (
                    <tr><td colSpan={4} className="px-6 py-6 text-center text-sm text-muted-foreground">No parameters configured for this process yet.</td></tr>
                  )}
                </tbody>
              </table>
            </SectionCard>
          )}

          <SectionCard title="DFM rules" note="Manufacturability checks for this process, plus any rule that applies to all processes (badged below). A check can have one rule for all materials plus separate overrides per material — the material-specific one wins.">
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
                {rulesFor(tab).map((r) => (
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
                        value={r.action}
                        onChange={async (e) => {
                          const action = e.target.value;
                          await engineApi.patch(`/dfm-rules/${r.id}`, { action });
                          setRules((prev) => prev.map((x) => (x.id === r.id ? { ...x, action } : x)));
                        }}
                        className="input-field text-sm py-1.5"
                      >
                        {['pass', 'warn', 'surcharge', 'consult', 'block'].map((a) => (
                          <option key={a} value={a}>{a}</option>
                        ))}
                      </select>
                    </td>
                    <td className="px-6 py-3"><ScopeBadge processFamily={r.processFamily} /></td>
                    <td className="px-6 py-3">
                      <input
                        type="checkbox"
                        checked={r.isActive}
                        onChange={async (e) => {
                          const isActive = e.target.checked;
                          await engineApi.patch(`/dfm-rules/${r.id}`, { isActive });
                          setRules((prev) => prev.map((x) => (x.id === r.id ? { ...x, isActive } : x)));
                        }}
                        className="h-4 w-4 accent-primary"
                      />
                    </td>
                  </tr>
                ))}
                {rulesFor(tab).length === 0 && (
                  <tr><td colSpan={6} className="px-6 py-6 text-center text-sm text-muted-foreground">No DFM rules for this process yet.</td></tr>
                )}
              </tbody>
            </table>

            {addingRuleFor === tab ? (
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
                {addRuleError && <p className="text-xs text-destructive">{addRuleError}</p>}
                <div className="flex gap-2">
                  <button
                    onClick={() => submitNewRule(tab)}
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
                onClick={() => setAddingRuleFor(tab)}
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
                {chargesFor(tab).map((c) => (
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
                    <td className="px-6 py-3"><ScopeBadge processFamily={c.processFamily} /></td>
                    <td className="px-6 py-3">
                      <input
                        type="checkbox"
                        checked={c.isActive}
                        onChange={async (e) => {
                          const isActive = e.target.checked;
                          await engineApi.patch(`/charges/${c.id}`, { isActive });
                          setCharges((prev) => prev.map((x) => (x.id === c.id ? { ...x, isActive } : x)));
                        }}
                        className="h-4 w-4 accent-primary"
                      />
                    </td>
                  </tr>
                ))}
                {chargesFor(tab).length === 0 && (
                  <tr><td colSpan={6} className="px-6 py-6 text-center text-sm text-muted-foreground">No post-processing charges for this process yet.</td></tr>
                )}
              </tbody>
            </table>
          </SectionCard>
        </div>
      )}

      {/* Back-Test Section (Always visible at bottom) */}
      <div className="mt-8">
        <SectionCard title="Back-Test Validation" note="Enter an OrderItem ID to recalculate its price using the *current live settings* shown above. Useful for tuning parameters before making them official.">
          <div className="p-6 space-y-4">
            <div className="flex gap-2 max-w-md">
              <input
                type="text"
                placeholder="OrderItem ID..."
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
