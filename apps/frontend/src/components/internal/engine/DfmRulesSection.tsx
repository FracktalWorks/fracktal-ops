import { useState } from 'react';
import { Check, Loader2, Plus, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { processFamilyLabel } from '@/config/processFamilies';
import { extractErrorMessage } from '@/lib/api';
import type { MaterialOption } from '@/types/customer';
import type { ProcessOption } from '@/types/internal';
import type { CreateRuleInput } from '@/hooks/useEngineConfig';
import { ScopeBadge, SectionCard, ValueCell } from '@/components/internal/engine/EnginePrimitives';
import type { DfmRule } from '@/components/internal/engine/types';

interface DfmRulesSectionProps {
  process: ProcessOption;
  rules: DfmRule[];
  materials: MaterialOption[];
  onSaveThreshold: (id: string, threshold: number) => Promise<void>;
  onPatchRule: (id: string, patch: Partial<Pick<DfmRule, 'action' | 'isActive'>>) => void;
  onCreateRule: (payload: CreateRuleInput) => Promise<void>;
}

const INITIAL_FORM = {
  check: '',
  threshold: '',
  severity: 'warning',
  action: 'warn',
  materialId: '',
  thisProcessOnly: false,
};

export function DfmRulesSection({
  process,
  rules,
  materials,
  onSaveThreshold,
  onPatchRule,
  onCreateRule,
}: DfmRulesSectionProps) {
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState(INITIAL_FORM);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const submit = async () => {
    if (!form.check.trim()) {
      setError('Check name is required (e.g. thin_wall, overhang).');
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await onCreateRule({
        processFamily: process.family,
        processId: form.thisProcessOnly ? process.id : null,
        check: form.check.trim(),
        threshold: form.threshold ? parseFloat(form.threshold) : null,
        severity: form.severity,
        action: form.action,
        materialId: form.materialId || null,
      });
      setAdding(false);
      setForm(INITIAL_FORM);
    } catch (err: any) {
      setError(extractErrorMessage(err, 'Failed to create rule.'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <SectionCard
      title="DFM rules"
      note="Manufacturability checks for this process, plus any rule that applies to all processes (badged below). A check can have a family-wide default, a process-specific override, a material-specific override, or both — the most specific one wins."
    >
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
          {rules.map((r) => (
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
                  <ValueCell value={r.threshold} onSave={(v) => onSaveThreshold(r.id, v)} />
                ) : (
                  <span className="text-sm text-muted-foreground">—</span>
                )}
              </td>
              <td className="px-6 py-3">
                <select
                  aria-label={`Action for ${r.check}`}
                  value={r.action}
                  onChange={(e) => onPatchRule(r.id, { action: e.target.value })}
                  className="input-field text-sm py-1.5"
                >
                  {['pass', 'warn', 'surcharge', 'consult', 'block'].map((a) => (
                    <option key={a} value={a}>
                      {a}
                    </option>
                  ))}
                </select>
              </td>
              <td className="px-6 py-3">
                <ScopeBadge processFamily={r.processFamily} processId={r.processId} />
              </td>
              <td className="px-6 py-3">
                <input
                  type="checkbox"
                  aria-label={`Active for ${r.check}`}
                  checked={r.isActive}
                  onChange={(e) => onPatchRule(r.id, { isActive: e.target.checked })}
                  className="h-4 w-4 accent-primary"
                />
              </td>
            </tr>
          ))}
          {rules.length === 0 && (
            <tr>
              <td colSpan={6} className="px-6 py-6 text-center text-sm text-muted-foreground">
                No DFM rules for this process yet.
              </td>
            </tr>
          )}
        </tbody>
      </table>

      {adding ? (
        <div className="p-4 border-t border-border space-y-3 bg-muted/20">
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
            <input
              placeholder="check (e.g. thin_wall)"
              value={form.check}
              onChange={(e) => setForm((p) => ({ ...p, check: e.target.value }))}
              className="input-field text-sm"
            />
            <input
              placeholder="threshold (optional)"
              type="number"
              step="any"
              value={form.threshold}
              onChange={(e) => setForm((p) => ({ ...p, threshold: e.target.value }))}
              className="input-field text-sm"
            />
            <select
              value={form.severity}
              onChange={(e) => setForm((p) => ({ ...p, severity: e.target.value }))}
              className="input-field text-sm"
            >
              {['info', 'warning', 'critical'].map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
            <select
              value={form.action}
              onChange={(e) => setForm((p) => ({ ...p, action: e.target.value }))}
              className="input-field text-sm"
            >
              {['pass', 'warn', 'surcharge', 'consult', 'block'].map((a) => (
                <option key={a} value={a}>
                  {a}
                </option>
              ))}
            </select>
            <select
              value={form.materialId}
              onChange={(e) => setForm((p) => ({ ...p, materialId: e.target.value }))}
              className="input-field text-sm"
            >
              <option value="">All materials</option>
              {materials.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
          </div>
          <label className="flex items-center gap-2 text-sm text-foreground cursor-pointer">
            <input
              type="checkbox"
              checked={form.thisProcessOnly}
              onChange={(e) => setForm((p) => ({ ...p, thisProcessOnly: e.target.checked }))}
              className="h-4 w-4 accent-primary"
            />
            Apply to this process only (unchecked = whole {processFamilyLabel(process.family)} family)
          </label>
          {error && <p className="text-xs text-destructive">{error}</p>}
          <div className="flex gap-2">
            <button onClick={submit} disabled={saving} className="btn-primary text-sm py-1.5 px-3">
              {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
              Save rule
            </button>
            <button
              onClick={() => {
                setAdding(false);
                setError(null);
              }}
              className="btn-secondary text-sm py-1.5 px-3"
            >
              <X className="h-3.5 w-3.5" />
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <button
          onClick={() => setAdding(true)}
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
  );
}
