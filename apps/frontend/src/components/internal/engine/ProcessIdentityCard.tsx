import { Trash2 } from 'lucide-react';
import { PROCESS_FAMILIES } from '@/config/processFamilies';
import type { ProcessOption } from '@/types/internal';
import { SectionCard, TextCell, ValueCell } from '@/components/internal/engine/EnginePrimitives';

interface ProcessIdentityCardProps {
  process: ProcessOption;
  onRename: (name: string) => Promise<void>;
  onChangeMultiplier: (baseMultiplier: number) => Promise<void>;
  onToggleField: (updates: Pick<Partial<ProcessOption>, 'family' | 'isActive'>) => void;
  onDelete: () => void;
}

export function ProcessIdentityCard({
  process,
  onRename,
  onChangeMultiplier,
  onToggleField,
  onDelete,
}: ProcessIdentityCardProps) {
  return (
    <SectionCard
      title="Process"
      note="This process's own identity — renaming it or changing its family/multiplier affects every quote that resolves to it."
    >
      <div className="p-4 flex flex-wrap items-center gap-x-8 gap-y-3">
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted-foreground uppercase tracking-wider">Name</span>
          <TextCell value={process.name} className="w-48" onSave={onRename} />
        </div>
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted-foreground uppercase tracking-wider">Family</span>
          <select
            aria-label="Process family"
            value={process.family}
            onChange={(e) => onToggleField({ family: e.target.value })}
            className="input-field text-sm py-1.5"
          >
            {PROCESS_FAMILIES.map((f) => (
              <option key={f.value} value={f.value}>
                {f.label}
              </option>
            ))}
          </select>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted-foreground uppercase tracking-wider">Base multiplier</span>
          <ValueCell value={process.baseMultiplier} min={0} onSave={onChangeMultiplier} />
        </div>
        <label className="flex items-center gap-2 cursor-pointer">
          <input
            type="checkbox"
            aria-label="Process active"
            checked={process.isActive}
            onChange={(e) => onToggleField({ isActive: e.target.checked })}
            className="h-4 w-4 accent-primary"
          />
          <span className="text-sm text-foreground">Active</span>
        </label>
        <button
          onClick={onDelete}
          className="ml-auto flex items-center gap-1.5 text-sm text-destructive hover:underline"
        >
          <Trash2 className="h-3.5 w-3.5" />
          Delete process
        </button>
      </div>
    </SectionCard>
  );
}
