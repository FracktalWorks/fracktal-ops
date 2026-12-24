import { Link } from 'react-router-dom';
import { ArrowRight, Clock, Mail, Phone } from 'lucide-react';
import { cn } from '@/lib/utils';
import { formatINR } from '@/lib/money';
import { useFollowUpsQuery, type FollowUp } from '@/hooks/useInternalData';

/** What the customer still has to do, in staff words. */
function nextStep(f: FollowUp): string {
  if (f.kind === 'quote_sent') return 'Accept or decline our quote';
  if (f.kind === 'standalone_quote') return 'Reply to our quote';
  // Online payment is paused: staff collect it and record it on the order page.
  return 'Collect payment for the accepted quote';
}

function shortDate(iso: string): string {
  return new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
}

function waitedLabel(days: number): string {
  if (days === 0) return 'Today';
  return `${days} business day${days === 1 ? '' : 's'}`;
}

/**
 * Everything waiting on the customer (#592): a quote we sent, or an accepted
 * order not yet paid. Flagged after N business days without a reply, so
 * staff know whom to chase. Nothing here closes an order.
 */
export function FollowUpsPanel({ limit = 8 }: { limit?: number }) {
  const { data, isLoading, isError, refetch } = useFollowUpsQuery();
  // A failure must not look like "nobody is waiting" (#592 review).
  if (isError) {
    return (
      <div className="card-industrial p-4 flex items-center justify-between gap-4" role="alert" data-testid="follow-ups-error">
        <p className="text-sm text-foreground">Couldn't load the customers we're waiting on.</p>
        <button type="button" className="btn-secondary px-3 py-1.5 text-sm" onClick={() => refetch()}>
          Retry
        </button>
      </div>
    );
  }
  if (isLoading || !data || data.items.length === 0) return null;
  const { items, needsFollowUp, thresholdBusinessDays, truncated } = data;

  return (
    <section className="card-industrial overflow-hidden animate-fade-in" aria-labelledby="follow-ups-heading" data-testid="follow-ups">
      <div className="p-4 border-b border-border flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 id="follow-ups-heading" className="font-semibold text-foreground">Waiting on customer</h2>
          <p className="text-xs text-muted-foreground mt-0.5">
            {needsFollowUp > 0
              ? `${needsFollowUp} need${needsFollowUp === 1 ? 's' : ''} a follow-up: no reply in ${thresholdBusinessDays}+ business days.`
              : `None past ${thresholdBusinessDays} business days yet.`}
          </p>
        </div>
        <span className="text-xs text-muted-foreground">{items.length} waiting</span>
      </div>
      <ul className="divide-y divide-border">
        {items.slice(0, limit).map((f) => {
          const who = f.customer?.company || f.customer?.name || 'Unknown customer';
          return (
            <li key={f.orderId || f.quoteId} className="p-4 flex flex-wrap items-center gap-x-4 gap-y-2" data-testid="follow-up-row">
              <div className="flex-1 min-w-[12rem]">
                <div className="flex flex-wrap items-center gap-2">
                  <Link to={f.href} className="text-sm font-medium text-foreground hover:underline">
                    {who}
                  </Link>
                  {f.orderNumber && <span className="font-mono text-xs text-muted-foreground">{f.orderNumber}</span>}
                  {f.quoteExpiresAt && (
                    <span
                      className={cn(
                        'px-2 py-0.5 rounded-full text-[10px] font-medium',
                        f.quoteExpired ? 'bg-destructive/10 text-destructive' : 'bg-muted text-muted-foreground',
                      )}
                      data-testid="follow-up-expiry"
                      title="The earliest expiry among the quote's parts"
                    >
                      {f.quoteExpired ? 'Quote expired' : `Quote expires ${shortDate(f.quoteExpiresAt)}`}
                    </span>
                  )}
                </div>
                <p className="text-xs text-muted-foreground mt-0.5">{nextStep(f)}</p>
                <div className="flex flex-wrap items-center gap-3 mt-1 text-xs">
                  {f.customer?.email && (
                    <a href={`mailto:${f.customer.email}`} className="inline-flex items-center gap-1 text-primary hover:underline">
                      <Mail className="h-3 w-3" aria-hidden />{f.customer.email}
                    </a>
                  )}
                  {f.customer?.phone && (
                    <a href={`tel:${f.customer.phone}`} className="inline-flex items-center gap-1 text-primary hover:underline">
                      <Phone className="h-3 w-3" aria-hidden />{f.customer.phone}
                    </a>
                  )}
                </div>
              </div>
              <span
                className={cn(
                  'px-2 py-1 rounded-md text-xs font-medium inline-flex items-center gap-1 tabular-nums',
                  f.needsFollowUp ? 'bg-amber-500/10 text-amber-700 dark:text-amber-400' : 'bg-muted text-muted-foreground',
                )}
                data-testid="follow-up-wait"
              >
                <Clock className="h-3 w-3" aria-hidden />
                {f.needsFollowUp ? 'Follow up · ' : ''}
                {waitedLabel(f.businessDaysWaiting)}
              </span>
              <span className="font-mono text-sm font-semibold text-foreground tabular-nums w-28 text-right">
                {f.total != null ? formatINR(f.total, false) : '—'}
              </span>
              <Link to={f.href} className="text-primary" aria-label={`Open ${who}`}>
                <ArrowRight className="h-4 w-4" />
              </Link>
            </li>
          );
        })}
      </ul>
      {items.length > limit && (
        <p className="p-3 text-center text-xs text-muted-foreground border-t border-border">
          Showing the {limit} most urgent of {items.length}.
        </p>
      )}
      {truncated && (
        <p className="p-3 text-center text-xs text-amber-700 dark:text-amber-400 border-t border-border" data-testid="follow-ups-truncated">
          Only the newest entries were checked; some older ones may be missing.
        </p>
      )}
    </section>
  );
}
