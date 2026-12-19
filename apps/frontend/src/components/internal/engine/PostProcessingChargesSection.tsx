import { useState } from 'react';
import { Check, Loader2, Plus, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { processFamilyLabel } from '@/config/processFamilies';
import { extractErrorMessage } from '@/lib/api';
import type { ProcessOption } from '@/types/internal';
import type { CreateChargeInput } from '@/hooks/useEngineConfig';
import { ScopeBadge, SectionCard, ValueCell } from '@/components/internal/engine/EnginePrimitives';
import type { Charge } from '@/components/internal/engine/types';

interface PostProcessingChargesSectionProps {
  process: ProcessOption;
  charges: Charge[];
  onSaveAmount: (id: string, amount: number) => Promise<void>;
  onPatchActive: (id: string, isActive: boolean) => void;
  onCreateCharge: (payload: CreateChargeInput) => Promise<void>;
}

const INITIAL_FORM = {
  name: '',
  trigger: 'manual',
  chargeType: 'flat',
  amount: '',
  thisProcessOnly: false,
};

export function PostProcessingChargesSection({
  process,
  charges,
  onSaveAmount,
  onPatchActive,
  onCreateCharge,
}: PostProcessingChargesSectionProps) {
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState(INITIAL_FORM);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const submit = async () => {
    if (!form.name.trim() || !form.amount.trim()) {
      setError('Name and amount are required.');
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await onCreateCharge({
        name: form.name.trim(),
        processFamily: process.family,
        processId: form.thisProcessOnly ? process.id : null,
        trigger: form.trigger,
        chargeType: form.chargeType,
        amount: parseFloat(form.amount),
      });
      setAdding(false);
      setForm(INITIAL_FORM);
    } catch (err: any) {
      setError(extractErrorMessage(err, 'Failed to create charge.'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <SectionCard
      title="Post-processing charges"
      note="Charges triggered for this process, plus any that apply to all processes (badged below)."
    >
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
          {charges.map((c) => (
            <tr key={c.id} className={cn('hover:bg-muted/30', !c.isActive && 'opacity-50')}>
              <td className="px-6 py-3 text-sm font-medium text-foreground">{c.name}</td>
              <td className="px-6 py-3 font-mono text-xs text-muted-foreground">{c.trigger}</td>
              <td className="px-6 py-3 font-mono text-xs text-muted-foreground">{c.chargeType}</td>
              <td className="px-6 py-3">
                <ValueCell value={c.amount} min={0} onSave={(v) => onSaveAmount(c.id, v)} />
              </td>
              <td className="px-6 py-3">
                <ScopeBadge processFamily={c.processFamily} processId={c.processId} />
              </td>
              <td className="px-6 py-3">
                <input
                  type="checkbox"
                  aria-label={`Active for ${c.name}`}
                  checked={c.isActive}
                  onChange={(e) => onPatchActive(c.id, e.target.checked)}
                  className="h-4 w-4 accent-primary"
                />
              </td>
            </tr>
          ))}
          {charges.length === 0 && (
            <tr>
              <td colSpan={6} className="px-6 py-6 text-center text-sm text-muted-foreground">
                No post-processing charges for this process yet.
              </td>
            </tr>
          )}
        </tbody>
      </table>

      {adding ? (
        <div className="p-4 border-t border-border space-y-3 bg-muted/20">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <input
              placeholder="name (e.g. Section joining)"
              value={form.name}
              onChange={(e) => setForm((p) => ({ ...p, name: e.target.value }))}
              className="input-field text-sm"
            />
            <select
              value={form.trigger}
              onChange={(e) => setForm((p) => ({ ...p, trigger: e.target.value }))}
              className="input-field text-sm"
            >
              {['manual', 'oversize_split', 'dfm_rule'].map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
            <select
              value={form.chargeType}
              onChange={(e) => setForm((p) => ({ ...p, chargeType: e.target.value }))}
              className="input-field text-sm"
            >
              {['flat', 'per_seam', 'per_cm2', 'per_hour'].map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
            <input
              placeholder="amount (₹)"
              type="number"
              step="any"
              min={0}
              value={form.amount}
              onChange={(e) => setForm((p) => ({ ...p, amount: e.target.value }))}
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
              Save charge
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
          Add charge for this process
        </button>
      )}
    </SectionCard>
  );
}
