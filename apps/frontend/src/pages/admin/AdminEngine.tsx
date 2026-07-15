import { useEffect, useMemo, useState } from 'react';
import axios from 'axios';
import { Gauge, SlidersHorizontal, ShieldAlert, Receipt, Check, Loader2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useAuthStore } from '@/store/authStore';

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

// ── Main page ────────────────────────────────────────────────────────────────
type Tab = 'settings' | 'parameters' | 'rules' | 'charges';

export default function AdminEngine() {
  const [tab, setTab] = useState<Tab>('settings');
  const [settings, setSettings] = useState<EngineSetting[]>([]);
  const [parameters, setParameters] = useState<ProcessParameter[]>([]);
  const [rules, setRules] = useState<DfmRule[]>([]);
  const [charges, setCharges] = useState<Charge[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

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
      setSettings(s.data.settings);
      setParameters(p.data.parameters);
      setRules(r.data.rules);
      setCharges(c.data.charges);
    } catch (err: any) {
      setLoadError(err?.response?.data?.detail || 'Failed to load engine configuration');
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { load(); }, []);

  const paramFamilies = useMemo(
    () => Array.from(new Set(parameters.map((p) => p.processFamily))).sort(),
    [parameters],
  );
  const [familyFilter, setFamilyFilter] = useState<string>('all');

  const tabs: { id: Tab; label: string; icon: any }[] = [
    { id: 'settings', label: 'Engine Settings', icon: Gauge },
    { id: 'parameters', label: 'Process Parameters', icon: SlidersHorizontal },
    { id: 'rules', label: 'DFM Rules', icon: ShieldAlert },
    { id: 'charges', label: 'Post-Processing Charges', icon: Receipt },
  ];

  return (
    <div className="space-y-6 animate-fade-in">
      <div>
        <h1 className="text-2xl font-bold text-foreground">Pricing Engine</h1>
        <p className="text-muted-foreground text-sm mt-1">
          Every value here feeds the live quote calculation — changes apply to the next quote, no deploy needed.
        </p>
      </div>

      {/* Tabs */}
      <div className="flex gap-2 border-b border-border">
        {tabs.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={cn(
              'flex items-center gap-2 px-4 py-2.5 text-sm font-medium border-b-2 -mb-px transition-colors',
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

      {/* ── Engine settings ── */}
      {!loading && tab === 'settings' && (
        <div className="card-industrial overflow-hidden">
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
              {settings.map((s) => (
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
        </div>
      )}

      {/* ── Process parameters ── */}
      {!loading && tab === 'parameters' && (
        <div className="space-y-4">
          <div className="flex gap-2 flex-wrap">
            {['all', ...paramFamilies].map((f) => (
              <button
                key={f}
                onClick={() => setFamilyFilter(f)}
                className={cn(
                  'px-3 py-1.5 rounded-full text-xs font-medium border transition-colors',
                  familyFilter === f
                    ? 'border-primary text-primary bg-primary/10'
                    : 'border-border text-muted-foreground hover:text-foreground',
                )}
              >
                {f === 'all' ? 'All processes' : f.replace('_', ' ').toUpperCase()}
              </button>
            ))}
          </div>
          <div className="card-industrial overflow-hidden">
            <table className="w-full">
              <thead>
                <tr className="border-b border-border bg-muted/50 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                  <th className="px-6 py-3">Process</th>
                  <th className="px-6 py-3">Parameter</th>
                  <th className="px-6 py-3">Value</th>
                  <th className="px-6 py-3">Description</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {parameters
                  .filter((p) => familyFilter === 'all' || p.processFamily === familyFilter)
                  .map((p) => (
                    <tr key={p.id} className="hover:bg-muted/30">
                      <td className="px-6 py-3 text-xs font-medium text-primary uppercase">{p.processFamily.replace('_', ' ')}</td>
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
                      <td className="px-6 py-3 text-sm text-muted-foreground max-w-md">{p.description}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ── DFM rules ── */}
      {!loading && tab === 'rules' && (
        <div className="card-industrial overflow-hidden">
          <table className="w-full">
            <thead>
              <tr className="border-b border-border bg-muted/50 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                <th className="px-6 py-3">Process</th>
                <th className="px-6 py-3">Check</th>
                <th className="px-6 py-3">Threshold</th>
                <th className="px-6 py-3">Action</th>
                <th className="px-6 py-3">Active</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rules.map((r) => (
                <tr key={r.id} className={cn('hover:bg-muted/30', !r.isActive && 'opacity-50')}>
                  <td className="px-6 py-3 text-xs font-medium text-primary uppercase">
                    {r.processFamily === '*' ? 'ALL' : r.processFamily.replace('_', ' ')}
                  </td>
                  <td className="px-6 py-3 font-mono text-sm text-foreground">{r.check}</td>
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
            </tbody>
          </table>
          <p className="px-6 py-3 text-xs text-muted-foreground border-t border-border">
            Actions: <b>warn</b> shows a banner · <b>surcharge</b> adds a charge · <b>consult</b> routes to internal review · <b>block</b> rejects the upload.
            Rule evaluation wiring lands in Phase 2–3; thresholds and actions configured here take effect then.
          </p>
        </div>
      )}

      {/* ── Charges ── */}
      {!loading && tab === 'charges' && (
        <div className="card-industrial overflow-hidden">
          <table className="w-full">
            <thead>
              <tr className="border-b border-border bg-muted/50 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                <th className="px-6 py-3">Charge</th>
                <th className="px-6 py-3">Process</th>
                <th className="px-6 py-3">Trigger</th>
                <th className="px-6 py-3">Type</th>
                <th className="px-6 py-3">Amount (₹)</th>
                <th className="px-6 py-3">Active</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {charges.map((c) => (
                <tr key={c.id} className={cn('hover:bg-muted/30', !c.isActive && 'opacity-50')}>
                  <td className="px-6 py-3 text-sm font-medium text-foreground">{c.name}</td>
                  <td className="px-6 py-3 text-xs font-medium text-primary uppercase">
                    {c.processFamily === '*' ? 'ALL' : c.processFamily}
                  </td>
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
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
