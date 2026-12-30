import { FileClock, PackageCheck, Ban } from 'lucide-react';
import { cn } from '@/lib/utils';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { ReviewStageBadge } from '@/components/internal/ReviewStageBadge';
import type { RequestStage } from '@/lib/todayQueue';

const PILL = 'inline-flex items-center gap-1 px-2 py-1 rounded-full text-xs font-medium';

/**
 * A request's stage on Orders & quotes. The quote-loop stages use the review
 * stage badge and the order stages the order status badge, so each reads
 * exactly as it does on the order page. Only the stages no status names
 * have their own words here.
 */
export function RequestStagePill({ stage, status }: { stage: RequestStage; status?: string }) {
  switch (stage) {
    case 'needs_quote':
    case 'quote_sent':
    case 'quote_rejected':
      return <ReviewStageBadge stage={stage} />;
    case 'awaiting_checkout':
      return <StatusBadge domain="order" status="model_confirmed" />;
    case 'awaiting_payment':
      return <StatusBadge domain="order" status="pending_payment" />;
    case 'quote_not_sent':
      return (
        <span data-testid="stage-quote_not_sent" className={cn(PILL, 'bg-amber-500/10 text-amber-700 dark:text-amber-400')}>
          <FileClock className="h-3 w-3" />
          Quote not sent
        </span>
      );
    case 'ready_for_production':
      return (
        <span data-testid="stage-ready_for_production" className={cn(PILL, 'bg-success/10 text-success')}>
          <PackageCheck className="h-3 w-3" />
          Ready for production
        </span>
      );
    case 'quote_closed':
      return status === 'rejected' ? (
        <ReviewStageBadge stage="quote_rejected" />
      ) : (
        <span className={cn(PILL, 'bg-muted text-muted-foreground')}>
          <Ban className="h-3 w-3" />
          {status === 'accepted' ? 'Quote accepted' : status === 'expired' ? 'Quote expired' : 'Quote closed'}
        </span>
      );
    default:
      // in_production … refunded, and 'other': the order's own status.
      return <StatusBadge domain="order" status={status || stage} />;
  }
}
