import { useState } from 'react';
import { Check, Loader2, Plus, X } from 'lucide-react';
import { processFamilyLabel } from '@/config/processFamilies';
import { extractErrorMessage } from '@/lib/api';
import type { ProcessOption } from '@/types/internal';
import type { CreateParameterInput } from '@/hooks/useEngineConfig';
import { ScopeBadge, SectionCard, ValueCell } from '@/components/internal/engine/EnginePrimitives';
import type { ProcessParameter } from '@/components/internal/engine/types';

interface ProcessParametersSectionProps {
  process: ProcessOption;
  parameters: ProcessParameter[];
  onSaveValue: (id: string, value: number) => Promise<void>;
  onCreateParameter: (payload: CreateParameterInput) => Promise<void>;
}

const INITIAL_FORM = { key: '', value: '', unit: '', description: '', thisProcessOnly: false };

export function ProcessParametersSection({
  process,
  parameters,
  onSaveValue,
  onCreateParameter,
}: ProcessParametersSectionProps) {
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState(INITIAL_FORM);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const submit = async () => {
    if (!form.key.trim() || !form.value.trim()) {
      setError('Key and value are required.');
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await onCreateParameter({
        processFamily: process.family,
        processId: form.thisProcessOnly ? process.id : null,
        key: form.key.trim(),
        value: parseFloat(form.value),
        unit: form.unit || null,
        description: form.description || `${form.key.trim()} (added via admin)`,
      });
      setAdding(false);
      setForm(INITIAL_FORM);
    } catch (err: any) {
      setError(extractErrorMessage(err, 'Failed to create parameter.'));
    } finally {
      setSaving(false);
    }
  };

  return (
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
          {parameters.map((p) => (
            <tr key={p.id} className="hover:bg-muted/30">
              <td className="px-6 py-3 font-mono text-sm text-foreground">{p.key}</td>
              <td className="px-6 py-3">
                <ValueCell
                  value={p.value}
                  min={p.minValue}
                  max={p.maxValue}
                  onSave={(v) => onSaveValue(p.id, v)}
                />
              </td>
              <td className="px-6 py-3 text-sm text-muted-foreground">{p.unit || '—'}</td>
              <td className="px-6 py-3">
                <ScopeBadge processFamily={p.processFamily} processId={p.processId} />
              </td>
              <td className="px-6 py-3 text-sm text-muted-foreground max-w-md">{p.description}</td>
            </tr>
          ))}
          {parameters.length === 0 && (
            <tr>
              <td colSpan={5} className="px-6 py-6 text-center text-sm text-muted-foreground">
                No parameters configured for this process yet.
              </td>
            </tr>
          )}
        </tbody>
      </table>

      {adding ? (
        <div className="p-4 border-t border-border space-y-3 bg-muted/20">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <input
              placeholder="key (e.g. machine_cost_per_hour)"
              value={form.key}
              onChange={(e) => setForm((p) => ({ ...p, key: e.target.value }))}
              className="input-field text-sm"
            />
            <input
              placeholder="value"
              type="number"
              step="any"
              value={form.value}
              onChange={(e) => setForm((p) => ({ ...p, value: e.target.value }))}
              className="input-field text-sm"
            />
            <input
              placeholder="unit (optional)"
              value={form.unit}
              onChange={(e) => setForm((p) => ({ ...p, unit: e.target.value }))}
              className="input-field text-sm"
            />
            <input
              placeholder="description"
              value={form.description}
              onChange={(e) => setForm((p) => ({ ...p, description: e.target.value }))}
              className="input-field text-sm"
            />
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
              Save parameter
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
          Add parameter for this process
        </button>
      )}
    </SectionCard>
  );
}
