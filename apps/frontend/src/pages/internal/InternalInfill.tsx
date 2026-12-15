import { useState } from 'react';
import { useAdminStore } from '@/store/adminStore';
import { useInfillOptionsQuery, usePrecisionOptionsQuery, useInvalidateReferenceData } from '@/hooks/useReferenceData';
import { Plus, Pencil, Trash2, Gauge, Target, X } from 'lucide-react';
import type { InfillOption, PrecisionOption } from '@/types/customer';
import { toast } from '@/hooks/use-toast';
import { extractErrorMessage } from '@/lib/api';

// ─────────────────────────────────────────────────────────────
// Infill Modal
// ─────────────────────────────────────────────────────────────
interface InfillModalProps {
  mode: 'add' | 'edit';
  initial?: InfillOption | null;
  onSave: (data: Omit<InfillOption, 'id'>) => void;
  onClose: () => void;
}

function InfillModal({ mode, initial, onSave, onClose }: InfillModalProps) {
  const [name, setName] = useState(initial?.name ?? '');
  const [percent, setPercent] = useState(initial?.percent?.toString() ?? '');
  const [description, setDescription] = useState(initial?.description ?? '');

  const handleSave = () => {
    onSave({
      name,
      percent: parseInt(percent) || 0,
      description: description || undefined,
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="card-industrial w-full max-w-sm p-6 space-y-4 relative bg-background border border-border rounded-xl shadow-2xl">
        <button
          onClick={onClose}
          className="absolute top-4 right-4 text-muted-foreground hover:text-foreground transition-colors"
        >
          <X className="h-5 w-5" />
        </button>
        <h2 className="text-xl font-bold text-foreground">
          {mode === 'add' ? 'Add Infill Option' : 'Edit Infill Option'}
        </h2>
        <div className="space-y-3">
          <div>
            <label className="text-sm font-medium text-foreground">Name</label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="input-field mt-1 w-full"
              placeholder="e.g. Standard"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-foreground">Infill Percentage (%)</label>
            <input
              type="number"
              min="1"
              max="100"
              value={percent}
              onChange={(e) => setPercent(e.target.value)}
              className="input-field mt-1 w-full"
              placeholder="e.g. 20"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-foreground">Description</label>
            <textarea
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="input-field mt-1 w-full h-20 resize-none"
              placeholder="Optional description"
            />
          </div>
        </div>
        <div className="flex justify-end gap-2 pt-2">
          <button onClick={onClose} className="btn-secondary">Cancel</button>
          <button
            onClick={handleSave}
            className="btn-primary"
            disabled={!name || !percent}
          >
            {mode === 'add' ? 'Add' : 'Save'}
          </button>
        </div>
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────
// Precision Modal
// ─────────────────────────────────────────────────────────────
interface PrecisionModalProps {
  mode: 'add' | 'edit';
  initial?: PrecisionOption | null;
  onSave: (data: Omit<PrecisionOption, 'id'>) => void;
  onClose: () => void;
}

function PrecisionModal({ mode, initial, onSave, onClose }: PrecisionModalProps) {
  const [name, setName] = useState(initial?.name ?? '');
  const [layerHeight, setLayerHeight] = useState(initial?.layerHeight?.toString() ?? '');
  const [description, setDescription] = useState(initial?.description ?? '');

  const handleSave = () => {
    onSave({
      name,
      layerHeight: parseFloat(layerHeight) || 0,
      description: description || undefined,
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="card-industrial w-full max-w-sm p-6 space-y-4 relative bg-background border border-border rounded-xl shadow-2xl">
        <button
          onClick={onClose}
          className="absolute top-4 right-4 text-muted-foreground hover:text-foreground transition-colors"
        >
          <X className="h-5 w-5" />
        </button>
        <h2 className="text-xl font-bold text-foreground">
          {mode === 'add' ? 'Add Precision Level' : 'Edit Precision Level'}
        </h2>
        <div className="space-y-3">
          <div>
            <label className="text-sm font-medium text-foreground">Name</label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="input-field mt-1 w-full"
              placeholder="e.g. Standard"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-foreground">Layer Height (mm)</label>
            <input
              type="number"
              step="0.01"
              min="0.01"
              value={layerHeight}
              onChange={(e) => setLayerHeight(e.target.value)}
              className="input-field mt-1 w-full"
              placeholder="e.g. 0.2"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-foreground">Description</label>
            <textarea
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="input-field mt-1 w-full h-20 resize-none"
              placeholder="Optional description"
            />
          </div>
        </div>
        <div className="flex justify-end gap-2 pt-2">
          <button onClick={onClose} className="btn-secondary">Cancel</button>
          <button
            onClick={handleSave}
            className="btn-primary"
            disabled={!name || !layerHeight}
          >
            {mode === 'add' ? 'Add' : 'Save'}
          </button>
        </div>
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────
// Main Page
// ─────────────────────────────────────────────────────────────
export default function InternalInfill() {
  // Reads migrated to useReferenceData.ts's react-query hooks (was
  // adminStore.ts's own fetch); mutations stay on adminStore.ts's real
  // network calls, followed by the matching invalidate*() so this page's
  // table reflects the write instead of showing stale cached data.
  const { data: infillOptions = [] } = useInfillOptionsQuery();
  const { data: precisionOptions = [] } = usePrecisionOptionsQuery();
  const { invalidateInfill, invalidatePrecision } = useInvalidateReferenceData();
  const {
    addInfillOption,
    updateInfillOption,
    deleteInfillOption,
    addPrecisionOption,
    updatePrecisionOption,
    deletePrecisionOption,
  } = useAdminStore();

  // Infill modal state
  const [infillModal, setInfillModal] = useState<{ open: boolean; mode: 'add' | 'edit'; item: InfillOption | null }>({
    open: false, mode: 'add', item: null,
  });

  // Precision modal state
  const [precisionModal, setPrecisionModal] = useState<{ open: boolean; mode: 'add' | 'edit'; item: PrecisionOption | null }>({
    open: false, mode: 'add', item: null,
  });

  // ── Infill handlers ────────────────────────────────────────
  const handleInfillSave = async (data: Omit<InfillOption, 'id'>) => {
    try {
      if (infillModal.mode === 'add') {
        await addInfillOption({ id: crypto.randomUUID(), ...data });
      } else if (infillModal.item) {
        await updateInfillOption(infillModal.item.id, data);
      }
      invalidateInfill();
      setInfillModal({ open: false, mode: 'add', item: null });
    } catch (err) {
      toast({
        title: infillModal.mode === 'add' ? 'Cannot add infill option' : 'Cannot update infill option',
        description: extractErrorMessage(err, 'Failed to save infill option.'),
        variant: 'destructive',
      });
    }
  };

  const handleInfillDelete = async (id: string) => {
    if (confirm('Delete this infill option?')) {
      try {
        await deleteInfillOption(id);
        invalidateInfill();
      } catch (err) {
        toast({
          title: 'Cannot delete infill option',
          description: extractErrorMessage(err, 'Failed to delete infill option.'),
          variant: 'destructive',
        });
      }
    }
  };

  // ── Precision handlers ─────────────────────────────────────
  const handlePrecisionSave = async (data: Omit<PrecisionOption, 'id'>) => {
    try {
      if (precisionModal.mode === 'add') {
        await addPrecisionOption({ id: crypto.randomUUID(), ...data });
      } else if (precisionModal.item) {
        await updatePrecisionOption(precisionModal.item.id, data);
      }
      invalidatePrecision();
      setPrecisionModal({ open: false, mode: 'add', item: null });
    } catch (err) {
      toast({
        title: precisionModal.mode === 'add' ? 'Cannot add precision level' : 'Cannot update precision level',
        description: extractErrorMessage(err, 'Failed to save precision level.'),
        variant: 'destructive',
      });
    }
  };

  const handlePrecisionDelete = async (id: string) => {
    if (confirm('Delete this precision level?')) {
      try {
        await deletePrecisionOption(id);
        invalidatePrecision();
      } catch (err) {
        toast({
          title: 'Cannot delete precision level',
          description: extractErrorMessage(err, 'Failed to delete precision level.'),
          variant: 'destructive',
        });
      }
    }
  };

  return (
    <div className="space-y-6">
      {/* ── Header ── */}
      <div className="flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
          <Gauge className="h-5 w-5 text-primary" />
        </div>
        <div>
          <h1 className="text-3xl font-bold text-foreground">Infill & Precision</h1>
          <p className="text-muted-foreground">Configure infill patterns and precision levels</p>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">

        {/* ── Infill Options ── */}
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold text-foreground flex items-center gap-2">
              <Gauge className="h-5 w-5 text-primary" />
              Infill Options
              <span className="ml-1 rounded-full bg-muted px-2 py-0.5 text-xs font-bold text-muted-foreground">
                {infillOptions.length}
              </span>
            </h2>
            <button
              onClick={() => setInfillModal({ open: true, mode: 'add', item: null })}
              className="btn-primary text-sm"
            >
              <Plus className="h-4 w-4" />
              Add
            </button>
          </div>

          <div className="card-industrial overflow-hidden">
            <table className="w-full">
              <thead>
                <tr className="border-b border-border bg-muted/50">
                  <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                    Name
                  </th>
                  <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                    Percent
                  </th>
                  <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                    Description
                  </th>
                  <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wider text-muted-foreground">
                    Actions
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {infillOptions.map((option) => (
                  <tr key={option.id} className="hover:bg-muted/30 transition-colors">
                    <td className="px-4 py-3">
                      <p className="font-medium text-foreground">{option.name}</p>
                    </td>
                    <td className="px-4 py-3">
                      <span className="rounded bg-primary/10 px-2 py-0.5 text-xs font-mono font-semibold text-primary">
                        {option.percent}%
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <span className="text-sm text-muted-foreground">
                        {option.description || '—'}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex justify-end gap-1">
                        <button
                          onClick={() => setInfillModal({ open: true, mode: 'edit', item: option })}
                          className="p-2 rounded hover:bg-muted transition-colors"
                          title="Edit"
                        >
                          <Pencil className="h-4 w-4 text-muted-foreground" />
                        </button>
                        <button
                          onClick={() => handleInfillDelete(option.id)}
                          className="p-2 rounded hover:bg-destructive/10 transition-colors"
                          title="Delete"
                        >
                          <Trash2 className="h-4 w-4 text-destructive" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
                {infillOptions.length === 0 && (
                  <tr>
                    <td colSpan={4} className="px-4 py-12 text-center text-muted-foreground text-sm">
                      No infill options yet.{' '}
                      <span className="text-primary font-medium">Click Add to get started.</span>
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* ── Precision Levels ── */}
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold text-foreground flex items-center gap-2">
              <Target className="h-5 w-5 text-primary" />
              Precision Levels
              <span className="ml-1 rounded-full bg-muted px-2 py-0.5 text-xs font-bold text-muted-foreground">
                {precisionOptions.length}
              </span>
            </h2>
            <button
              onClick={() => setPrecisionModal({ open: true, mode: 'add', item: null })}
              className="btn-primary text-sm"
            >
              <Plus className="h-4 w-4" />
              Add
            </button>
          </div>

          <div className="card-industrial overflow-hidden">
            <table className="w-full">
              <thead>
                <tr className="border-b border-border bg-muted/50">
                  <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                    Name
                  </th>
                  <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                    Layer Height
                  </th>
                  <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                    Description
                  </th>
                  <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wider text-muted-foreground">
                    Actions
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {precisionOptions.map((option) => (
                  <tr key={option.id} className="hover:bg-muted/30 transition-colors">
                    <td className="px-4 py-3">
                      <p className="font-medium text-foreground">{option.name}</p>
                    </td>
                    <td className="px-4 py-3">
                      <span className="rounded bg-muted px-2 py-0.5 text-xs font-mono font-semibold text-muted-foreground">
                        {option.layerHeight}mm
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <span className="text-sm text-muted-foreground">
                        {option.description || '—'}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex justify-end gap-1">
                        <button
                          onClick={() => setPrecisionModal({ open: true, mode: 'edit', item: option })}
                          className="p-2 rounded hover:bg-muted transition-colors"
                          title="Edit"
                        >
                          <Pencil className="h-4 w-4 text-muted-foreground" />
                        </button>
                        <button
                          onClick={() => handlePrecisionDelete(option.id)}
                          className="p-2 rounded hover:bg-destructive/10 transition-colors"
                          title="Delete"
                        >
                          <Trash2 className="h-4 w-4 text-destructive" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
                {precisionOptions.length === 0 && (
                  <tr>
                    <td colSpan={4} className="px-4 py-12 text-center text-muted-foreground text-sm">
                      No precision levels yet.{' '}
                      <span className="text-primary font-medium">Click Add to get started.</span>
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* ── Infill Modal ── */}
      {infillModal.open && (
        <InfillModal
          mode={infillModal.mode}
          initial={infillModal.item}
          onSave={handleInfillSave}
          onClose={() => setInfillModal({ open: false, mode: 'add', item: null })}
        />
      )}

      {/* ── Precision Modal ── */}
      {precisionModal.open && (
        <PrecisionModal
          mode={precisionModal.mode}
          initial={precisionModal.item}
          onSave={handlePrecisionSave}
          onClose={() => setPrecisionModal({ open: false, mode: 'add', item: null })}
        />
      )}
    </div>
  );
}
