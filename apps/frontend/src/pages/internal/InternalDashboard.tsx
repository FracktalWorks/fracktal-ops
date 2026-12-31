import { useMemo, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Plus, RotateCw } from 'lucide-react';
import { cn } from '@/lib/utils';
import { FollowUpsPanel } from '@/components/internal/FollowUpsPanel';
import { useQuotesQuery, useWorkQueueOrdersQuery, useNeedsQuoteOrdersQuery, WORK_QUEUE_LIMIT } from '@/hooks/useInternalData';
import { awaitingCustomer, filterNeedsQuoteOrders, groupQuoteLines, type QuoteLine } from '@/lib/quoteRows';
import { formatINR } from '@/lib/money';
import {
  customerName,
  dueDate,
  floorColumns,
  isAwaitingRecordedPayment,
  isLate,
  isReadyForProduction,
  oldestFirst,
  orderStage,
  partsNeedingPrice,
  waitedFor,
  type TodayOrder,
} from '@/lib/todayQueue';

const ROWS_PER_BLOCK = 5;

// ── One block of the work queue ─────────────────────────────────────────────
// A count that couldn't be loaded shows "?", never 0: a failed request must
// not read as "nothing to do" (the #433 bug class).
function QueueBlock({
  title,
  count,
  note,
  isLoading,
  isError,
  onRetry,
  empty,
  footer,
  children,
  testId,
}: {
  title: string;
  count: number;
  note?: ReactNode;
  isLoading: boolean;
  isError: boolean;
  onRetry: () => void;
  empty: string;
  footer?: ReactNode;
  children?: ReactNode;
  testId: string;
}) {
  const headingId = `${testId}-heading`;
  return (
    <section className="card-industrial overflow-hidden" aria-labelledby={headingId} data-testid={testId}>
      <div className="p-4 border-b border-border flex flex-wrap items-center gap-x-3 gap-y-1">
        <h2 id={headingId} className="font-semibold text-foreground">{title}</h2>
        <span className="font-mono text-xl font-bold text-foreground tabular-nums" data-testid={`${testId}-count`}>
          {isError ? '?' : isLoading ? '–' : count}
        </span>
        {!isLoading && !isError && note && <span className="text-xs text-muted-foreground">{note}</span>}
      </div>
      {isError ? (
        <div className="p-4 flex items-center justify-between gap-4" role="alert">
          <p className="text-sm text-foreground">Couldn't load this list, so the count is unknown.</p>
          <button type="button" onClick={onRetry} className="btn-secondary px-3 py-1.5 text-sm inline-flex items-center gap-1">
            <RotateCw className="h-3.5 w-3.5" aria-hidden /> Try again
          </button>
        </div>
      ) : isLoading ? (
        <div className="p-4 space-y-2" role="status" aria-busy="true" aria-label={`Loading ${title}`}>
          {[90, 70, 80].map((w) => (
            <div key={w} className="h-3 rounded bg-muted animate-pulse" style={{ width: `${w}%` }} />
          ))}
        </div>
      ) : count === 0 ? (
        <p className="px-4 py-3 text-sm text-muted-foreground">{empty}</p>
      ) : (
        <>
          {children}
          {footer && <div className="px-4 py-2 border-t border-border text-xs flex justify-between text-muted-foreground">{footer}</div>}
        </>
      )}
    </section>
  );
}

function OrderRow({
  order,
  detail,
  age,
  action,
  late,
}: {
  order: TodayOrder;
  detail: ReactNode;
  age: string;
  action: string;
  late?: boolean;
}) {
  return (
    <li className="px-4 py-3 flex flex-wrap items-center gap-x-4 gap-y-1">
      <Link to={`/dashboard/orders/${order.id}`} className="font-mono text-sm font-semibold text-foreground hover:underline w-40 shrink-0">
        {order.orderNumber}
      </Link>
      <div className="flex-1 min-w-[12rem]">
        <p className="text-sm text-foreground">{customerName(order)}</p>
        <p className="text-xs text-muted-foreground">{detail}</p>
      </div>
      <span className={cn('text-xs tabular-nums w-24', late ? 'font-semibold text-destructive' : 'text-muted-foreground')}>{age}</span>
      <Link
        to={`/dashboard/orders/${order.id}`}
        className="btn-secondary px-3 py-1.5 text-xs inline-flex items-center gap-1"
        aria-label={`${action} for ${order.orderNumber}`}
      >
        {action} <ArrowRight className="h-3 w-3" aria-hidden />
      </Link>
    </li>
  );
}

function Kpi({ value, label, rule, testId }: { value: ReactNode; label: string; rule: string; testId?: string }) {
  return (
    <div className="card-industrial p-4">
      <p className="font-mono text-xl font-bold text-foreground tabular-nums" data-testid={testId}>{value}</p>
      <p className="text-sm text-foreground mt-0.5">{label}</p>
      <p className="text-[11px] text-muted-foreground mt-1">{rule}</p>
    </div>
  );
}

export default function InternalDashboard() {
  // Shares its cache with the list pages (same query keys, useInternalData.ts).
  const quotesQuery = useQuotesQuery();
  // Every open order, by status (useInternalData.ts): delivered and cancelled
  // orders can't crowd open ones out of the row limit.
  const ordersQuery = useWorkQueueOrdersQuery();
  const needsQuoteQuery = useNeedsQuoteOrdersQuery();

  const quoteLines = (quotesQuery.data || []) as QuoteLine[];
  const orders = (ordersQuery.data?.orders || []) as TodayOrder[];
  const ordersTruncated = !!ordersQuery.data && ordersQuery.data.total > ordersQuery.data.orders.length;

  // ── 1. Needs a quote: the server's canonical list (#630). If that request
  // fails but the orders list loaded, the same rule over the orders list.
  const needsQuote = useMemo(() => {
    const source = needsQuoteQuery.data ?? (needsQuoteQuery.isError ? ordersQuery.data?.orders : undefined);
    return oldestFirst(filterNeedsQuoteOrders((source ?? []) as any[]) as TodayOrder[]);
  }, [needsQuoteQuery.data, needsQuoteQuery.isError, ordersQuery.data]);
  const needsQuoteLoading = needsQuoteQuery.isLoading || (needsQuoteQuery.isError && ordersQuery.isLoading);
  const needsQuoteError = needsQuoteQuery.isError && ordersQuery.isError;

  // ── Record a payment, ready for production, on the floor (open orders).
  const awaitingPayment = useMemo(() => oldestFirst(orders.filter(isAwaitingRecordedPayment)), [orders]);
  const awaitingPaymentCount = useMemo(
    () => orders.filter((o) => orderStage(o) === 'awaiting_payment').length,
    [orders],
  );
  const ready = useMemo(() => oldestFirst(orders.filter(isReadyForProduction)), [orders]);
  const floor = useMemo(() => floorColumns(orders), [orders]);
  const onFloor = floor.reduce((n, c) => n + c.orders.length, 0);
  const lateCount = floor.reduce((n, c) => n + c.orders.filter((o) => isLate(o)).length, 0);

  // ── Numbers (below the work).
  const requests = useMemo(() => groupQuoteLines(quoteLines), [quoteLines]);
  const pendingQuotes = awaitingCustomer(requests);
  const pipelineValue = pendingQuotes.reduce((sum, r) => sum + r.total, 0);
  const weekAgo = Date.now() - 7 * 24 * 60 * 60 * 1000;
  const quotesThisWeek = requests.filter((r) => r.lines.some((l) => l.sentAt && new Date(l.sentAt).getTime() >= weekAgo)).length;
  const today = new Date().toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long' });
  const quotesUnknown = quotesQuery.isError ? '?' : quotesQuery.isLoading ? '–' : null;
  const ordersUnknown = ordersQuery.isError ? '?' : ordersQuery.isLoading ? '–' : null;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-3xl font-bold text-foreground">Today</h1>
          <p className="text-sm text-muted-foreground mt-1">{today} · what needs us, in the order to do it</p>
        </div>
        <Link to="/dashboard/quote/new" className="btn-primary">
          <Plus className="h-4 w-4" aria-hidden /> New quote
        </Link>
      </div>

      <QueueBlock
        title="Needs a quote"
        testId="today-needs-quote"
        count={needsQuote.length}
        note={needsQuote[0]?.placedAt ? `Oldest waiting ${waitedFor(needsQuote[0].placedAt)}. The customer can't pay until we quote.` : undefined}
        isLoading={needsQuoteLoading}
        isError={needsQuoteError}
        onRetry={() => { needsQuoteQuery.refetch(); ordersQuery.refetch(); }}
        empty="No submitted orders are waiting for a quote."
        footer={<><span>Oldest first</span><Link to="/dashboard/orders?stage=needs_quote" className="text-primary hover:underline">View all {needsQuote.length} →</Link></>}
      >
        <ul className="divide-y divide-border">
          {needsQuote.slice(0, ROWS_PER_BLOCK).map((o) => {
            const rejected = o.reviewStage === 'quote_rejected';
            const unpriced = partsNeedingPrice(o);
            const total = o.items?.length ?? 0;
            return (
              <OrderRow
                key={o.id}
                order={o}
                detail={rejected
                  ? 'The customer declined our quote: revise it or cancel the order'
                  : unpriced > 0
                    ? `${unpriced} of ${total} part${total === 1 ? '' : 's'} need${unpriced === 1 ? 's' : ''} a price`
                    : `${total} part${total === 1 ? '' : 's'}, all priced: check and send the quote`}
                age={waitedFor(o.placedAt)}
                action={rejected ? 'Revise quote' : 'Build quote'}
              />
            );
          })}
        </ul>
      </QueueBlock>

      {/* Whom to chase (#592): the server's follow-up list and threshold. */}
      <FollowUpsPanel />

      <QueueBlock
        title="Record a payment"
        testId="today-payment"
        count={awaitingPayment.length}
        note="Bank transfer or Pay Later, no payment recorded. Record it, or send to production with a reason."
        isLoading={ordersQuery.isLoading}
        isError={ordersQuery.isError}
        onRetry={() => ordersQuery.refetch()}
        empty="No placed order is waiting for a payment to be recorded."
        footer={<><span>Oldest first</span><Link to="/dashboard/orders?stage=awaiting_payment" className="text-primary hover:underline">Awaiting payment in Orders &amp; quotes →</Link></>}
      >
        <ul className="divide-y divide-border">
          {awaitingPayment.slice(0, ROWS_PER_BLOCK).map((o) => {
            const parts = o.items?.length ?? 0;
            return (
              <OrderRow
                key={o.id}
                order={o}
                detail={`${parts} part${parts === 1 ? '' : 's'} · ${formatINR(o.totalAmount ?? 0, false)} due`}
                age={waitedFor(o.placedAt)}
                action="Record payment"
              />
            );
          })}
        </ul>
      </QueueBlock>

      <QueueBlock
        title="Ready for production"
        testId="today-ready"
        count={ready.length}
        note="Paid or payment recorded, not sent yet."
        isLoading={ordersQuery.isLoading}
        isError={ordersQuery.isError}
        onRetry={() => ordersQuery.refetch()}
        empty="Nothing paid is waiting to be sent to production."
        footer={<><span>Oldest first</span><Link to="/dashboard/orders?stage=ready_for_production" className="text-primary hover:underline">Ready for production in Orders &amp; quotes →</Link></>}
      >
        <ul className="divide-y divide-border">
          {ready.slice(0, ROWS_PER_BLOCK).map((o) => {
            const parts = o.items?.length ?? 0;
            return (
              <OrderRow
                key={o.id}
                order={o}
                detail={`${parts} part${parts === 1 ? '' : 's'} · ${formatINR(o.totalAmount ?? 0, false)}`}
                age={waitedFor(o.paidAt ?? o.updatedAt ?? o.placedAt)}
                action="Send to production"
              />
            );
          })}
        </ul>
      </QueueBlock>

      <QueueBlock
        title="On the floor"
        testId="today-floor"
        count={onFloor}
        note={lateCount > 0
          ? <span className="font-semibold text-destructive">{lateCount} past the promised date</span>
          : 'All on time.'}
        isLoading={ordersQuery.isLoading}
        isError={ordersQuery.isError}
        onRetry={() => ordersQuery.refetch()}
        empty="Nothing is in production or with the courier."
        footer={<><span>Due = estimated business days from the start of production</span><Link to="/dashboard/orders?stage=in_production" className="text-primary hover:underline">In production in Orders &amp; quotes →</Link></>}
      >
        <div className="p-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {floor.map((col) => (
            <div key={col.status} className="rounded-lg border border-border" data-testid={`floor-${col.status}`}>
              <div className="px-3 py-2 border-b border-border flex justify-between text-sm font-semibold text-foreground">
                <span>{col.label}</span>
                <span className="font-mono tabular-nums">{col.orders.length}</span>
              </div>
              <ul className="divide-y divide-border">
                {col.orders.slice(0, 3).map((o) => {
                  const due = dueDate(o);
                  const late = isLate(o);
                  return (
                    <li key={o.id} className="px-3 py-2 text-xs">
                      <Link to={`/dashboard/orders/${o.id}`} className="font-mono font-semibold text-foreground hover:underline">{o.orderNumber}</Link>
                      <p className={cn(late ? 'font-semibold text-destructive' : 'text-muted-foreground')}>
                        {customerName(o)}
                        {due ? ` · ${late ? 'was due' : 'due'} ${due.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })}` : ''}
                      </p>
                    </li>
                  );
                })}
                {col.orders.length > 3 && <li className="px-3 py-2 text-xs text-muted-foreground">+{col.orders.length - 3} more</li>}
                {col.orders.length === 0 && <li className="px-3 py-2 text-xs text-muted-foreground">None</li>}
              </ul>
            </div>
          ))}
        </div>
      </QueueBlock>

      {ordersTruncated && (
        <p role="alert" className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-amber-700 dark:text-amber-400" data-testid="today-truncated">
          More than {WORK_QUEUE_LIMIT} open orders: the oldest aren't shown above. Use Orders &amp; quotes to see them all.
        </p>
      )}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Kpi value={quotesUnknown ?? pendingQuotes.length} label="Quotes with customers" rule="Sent, waiting for the customer's answer" />
        <Kpi value={quotesUnknown ?? formatINR(pipelineValue, false)} label="Value with customers" rule="Total of those quotes (incl. GST & delivery)" testId="dashboard-pipeline-value" />
        <Kpi value={quotesUnknown ?? quotesThisWeek} label="Quotes sent, last 7 days" rule="Requests with a part sent in the last 7 days" />
        <Kpi value={ordersUnknown ?? awaitingPaymentCount + ready.length + onFloor} label="Orders in work" rule="Awaiting payment + ready for production + on the floor" />
      </div>
    </div>
  );
}
