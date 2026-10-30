import { FileQuestion, Send, XCircle } from 'lucide-react';
import { cn } from '@/lib/utils';

/** Must match apps/backend/app/services/review_stage.py. */
export const NEEDS_QUOTE = 'needs_quote';

const STAGES: Record<string, { label: string; color: string; icon: typeof Send }> = {
  needs_quote: { label: 'Needs a quote', color: 'bg-amber-500/10 text-amber-700 dark:text-amber-400', icon: FileQuestion },
  quote_sent: { label: 'Quote sent', color: 'bg-sky-500/10 text-sky-600 dark:text-sky-400', icon: Send },
  quote_rejected: { label: 'Quote rejected', color: 'bg-destructive/10 text-destructive', icon: XCircle },
};

/** Where a submitted (review-before-payment) order is in the quote loop. */
export function ReviewStageBadge({ stage, className }: { stage: string; className?: string }) {
  const entry = STAGES[stage];
  if (!entry) return null;
  const Icon = entry.icon;
  return (
    <span
      data-testid={`review-stage-${stage}`}
      className={cn('inline-flex items-center gap-1 px-2 py-1 rounded-full text-xs font-medium', entry.color, className)}
    >
      <Icon className="h-3 w-3" />
      {entry.label}
    </span>
  );
}
