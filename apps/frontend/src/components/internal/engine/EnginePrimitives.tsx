import { useEffect, useState, type ReactNode } from 'react';
import { Check, Loader2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { normalizeNumericInput } from '@/lib/money';

type SaveState = 'idle' | 'saving' | 'saved' | 'error';

// ── Editable numeric cell with range validation + save feedback ─────────────
export function ValueCell({
  value,
  min,
  max,
  onSave,
}: {
  value: number;
  min?: number | null;
  max?: number | null;
  onSave: (v: number) => Promise<void>;
}) {
  const normalizedValue = normalizeNumericInput(value);
  const normalizedNum = parseFloat(normalizedValue);
  const [draft, setDraft] = useState(normalizedValue);
  const [state, setState] = useState<SaveState>('idle');
  useEffect(() => {
    setDraft(normalizedValue);
  }, [normalizedValue]);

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
        onChange={(e) => {
          setDraft(e.target.value);
          setState('idle');
        }}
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
export function TextCell({
  value,
  onSave,
  className,
}: {
  value: string;
  onSave: (v: string) => Promise<void>;
  className?: string;
}) {
  const [draft, setDraft] = useState(value);
  const [state, setState] = useState<SaveState>('idle');
  useEffect(() => {
    setDraft(value);
  }, [value]);

  const commit = async () => {
    if (draft === value || !draft.trim()) {
      setDraft(value);
      return;
    }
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
        onChange={(e) => {
          setDraft(e.target.value);
          setState('idle');
        }}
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
export function SectionCard({
  title,
  note,
  children,
}: {
  title: string;
  note?: string;
  children: ReactNode;
}) {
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
export function ScopeBadge({
  processFamily,
  processId,
}: {
  processFamily: string | null;
  processId?: string | null;
}) {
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
