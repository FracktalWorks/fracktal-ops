import { Pencil, HelpCircle, Check } from 'lucide-react';
import { cn } from '@/lib/utils';
import { Checkbox } from '@/components/ui/checkbox';

/**
 * A priced part collapsed to one line (#343). The customer acts once for the
 * whole project (the page's Continue), so a line has no Continue/Get Help of
 * its own: a checkbox decides whether the part goes in this round, ✎ re-opens
 * the full configurator card, and "Ask an engineer" is a quiet secondary link.
 */
export interface PartLineProps {
  id: string;
  name: string;
  summary: string; // e.g. "PLA · Black · ×10"
  variant: 'ready' | 'review';
  dfmScore?: number; // 0-100, display only (grouping uses the server verdict)
  totalPrice?: number;
  reasons?: string[]; // review lines: why engineers need to look
  selected: boolean;
  helpRequested?: boolean; // already with the team: not resent, not selectable
  onToggle: (selected: boolean) => void;
  onEdit: () => void;
  onAskEngineer?: () => void;
}

export function PartLine({
  id, name, summary, variant, dfmScore, totalPrice, reasons = [], selected,
  helpRequested = false, onToggle, onEdit, onAskEngineer,
}: PartLineProps) {
  const scoreTone =
    dfmScore === undefined ? 'text-muted-foreground' : dfmScore >= 80 ? 'text-emerald-600 dark:text-emerald-500' : dfmScore >= 30 ? 'text-amber-600 dark:text-amber-500' : 'text-red-600 dark:text-red-500';

  return (
    <div
      data-testid={`part-line-${id}`}
      className={cn(
        'flex flex-col gap-1 rounded-lg border px-3 py-2.5 transition-colors',
        selected && !helpRequested ? 'border-border bg-card' : 'border-border/60 bg-card/50',
      )}
    >
      <div className="flex items-center gap-3 min-w-0">
        {helpRequested ? (
          <span className="flex h-4 w-4 items-center justify-center" aria-hidden>
            <Check className="h-3.5 w-3.5 text-amber-600 dark:text-amber-500" />
          </span>
        ) : (
          <Checkbox
            id={`part-line-check-${id}`}
            checked={selected}
            onCheckedChange={(v) => onToggle(v === true)}
            aria-label={`Include ${name}`}
          />
        )}
        <label htmlFor={`part-line-check-${id}`} className="min-w-0 flex-1 cursor-pointer">
          <span className="block truncate text-sm font-medium text-foreground">{name}</span>
          <span className="block truncate text-xs text-muted-foreground">{summary}</span>
        </label>
        {dfmScore !== undefined && (
          <span className={cn('shrink-0 text-xs font-semibold tabular-nums', scoreTone)} title="DFM score">
            DFM {dfmScore}
          </span>
        )}
        {variant === 'ready' && totalPrice !== undefined && (
          <span className="shrink-0 text-sm font-semibold tabular-nums text-foreground">
            ₹{totalPrice.toLocaleString('en-IN', { maximumFractionDigits: 2 })}
          </span>
        )}
        {helpRequested && (
          <span className="shrink-0 rounded-full bg-amber-500/10 px-2 py-0.5 text-[11px] font-medium text-amber-700 dark:text-amber-500">
            With our team
          </span>
        )}
        <button
          type="button"
          onClick={onEdit}
          className="shrink-0 rounded-md p-1.5 text-muted-foreground hover:bg-secondary hover:text-foreground"
          aria-label={`Edit ${name}`}
          title="Edit"
        >
          <Pencil className="h-3.5 w-3.5" />
        </button>
      </div>
      {variant === 'review' && reasons.length > 0 && (
        <p className="pl-7 text-xs text-amber-800 dark:text-amber-500/90">{reasons.join(' · ')}</p>
      )}
      {onAskEngineer && !helpRequested && (
        <button
          type="button"
          onClick={onAskEngineer}
          className="ml-7 inline-flex w-fit items-center gap-1 text-[11px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
        >
          <HelpCircle className="h-3 w-3" /> Ask a question about this part
        </button>
      )}
    </div>
  );
}
