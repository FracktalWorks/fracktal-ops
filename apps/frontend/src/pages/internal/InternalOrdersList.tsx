import { useMemo, type ReactNode } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { AlertCircle, Package, Plus, RotateCw } from 'lucide-react';
import {
  useAwaitingCheckoutOrdersQuery,
  useNeedsQuoteOrdersQuery,
  useOrdersQuery,
  useQuotesQuery,
  useWorkQueueOrdersQuery,
} from '@/hooks/useInternalData';
import { PageHeader } from '@/components/shared/PageHeader';
import { DataTable, type DataTableColumn } from '@/components/shared/DataTable';
import { RequestStagePill } from '@/components/internal/RequestStagePill';
import type { OrderItem } from '@/types/internal';
import { groupQuoteLines, isStaffWalkInDraft, quoteLineName, type QuoteLine, type QuoteRow } from '@/lib/quoteRows';
import {
  STAGE_INFO,
  STAGE_TABS,
  byWaitingThenAge,
  orderStage,
  orderWaitingOn,
  partsNeedingPrice,
  stageInTab,
  stageSince,
  staffQuoteStage,
  tabForLegacyFilter,
  waitedFor,
  type RequestStage,
  type StageAction,
  type StageTab,
  type TodayOrder,
  type WaitingOn,
} from '@/lib/todayQueue';
import { formatINR } from '@/lib/money';
import { formatDate } from '@/lib/formatDate';
import { cn } from '@/lib/utils';

/** A staff orders-list order, as /api/customers/orders/* return it. */
interface ListOrder extends Omit<TodayOrder, 'items' | 'customer'> {
  subtotal?: number;
  billingCompany?: string | null;
  contactEmail?: string | null;
  customer?: { name?: string | null; email?: string | null; company?: string | null } | null;
  items?: OrderItem[];
}

/** One request: a customer order, or a staff quote with no order (walk-in). */
interface RequestRow {
  key: string;
  number: string;
  /** How it came in: submitted for review before payment, checked out, or a walk-in staff quote */
  origin: string;
  href: string;
  customerName: string;
  customerCompany: string;
  parts: number;
  unpricedParts: number;
  /** null: no part is priced yet */
  total: number | null;
  stage: RequestStage;
  /** The order or quote status, for stages that show it */
  status?: string;
  waitingOn: WaitingOn | null;
  since: string | null;
  searchKeys: (string | null | undefined)[];
}

const TAB_LABELS: Record<StageTab, string> = {
  open: 'Open',
  needs_quote: 'Needs a quote',
  quote_sent: 'Quote sent',
  awaiting_payment: 'Awaiting payment',
  ready_for_production: 'Ready for production',
  in_production: 'In production',
  shipped: 'Shipped',
  closed: 'Closed',
};

const ACTION_LABELS: Record<StageAction, string> = {
  build_quote: 'Build quote',
  revise_quote: 'Create revised quote',
  send_quote: 'Send quote',
  record_payment: 'Record payment',
  send_to_production: 'Send to production',
  open_order: 'Open order',
};

const WAITING_LABELS: Record<WaitingOn, string> = { us: 'Us', customer: 'Customer', courier: 'Courier' };
const WAITING_CHIPS: WaitingOn[] = ['us', 'customer', 'courier'];

const SINCE_HINT = 'Approximate: counted from the last update, the quote send time or the payment, not from when the request entered this stage.';

interface QueryState {
  isLoading?: boolean;
  isError?: boolean;
  refetch?: () => unknown;
}

const priced = (n: number | null | undefined) => (n ?? 0) > 0;

function latestSentAt(lines: QuoteLine[]): string | null {
  return lines.reduce<string | null>((m, l) => (l.sentAt && (!m || l.sentAt > m) ? l.sentAt : m), null);
}

function orderRow(o: ListOrder, quote: QuoteRow | undefined): RequestRow {
  const stage = orderStage(o as TodayOrder);
  const items = o.items ?? [];
  // Once staff have sent an active quote it is the price, not the customer's own (#433).
  // Cancelled/superseded quote lines do not override the order's actual parts or total.
  const sentQuote =
    quote && quote.lines.some((l) => l.sentAt && l.status !== 'cancelled' && l.status !== 'superseded')
      ? quote
      : undefined;
  const unpricedParts = sentQuote
    ? sentQuote.lines.filter((l) => !priced(l.calculatedPrice)).length
    : partsNeedingPrice(o as TodayOrder);
  const anyPriced = sentQuote
    ? sentQuote.lines.some((l) => priced(l.calculatedPrice))
    : items.length === 0 || items.some((i) => priced(i.totalPrice));
  return {
    key: `order:${o.id}`,
    number: o.orderNumber,
    origin: o.reviewBeforePayment ? 'Review' : 'Checkout',
    href: `/dashboard/orders/${o.id}`,
    customerName: o.billingName || o.customer?.name || '—',
    customerCompany: o.billingCompany || o.customer?.company || '',
    // The sent quote's parts, like its total: it may leave parts out (#433).
    parts: sentQuote ? sentQuote.lines.length : items.length,
    unpricedParts,
    total: anyPriced ? (sentQuote ? sentQuote.total : o.totalAmount ?? 0) : null,
    stage,
    status: stage === 'other' ? o.status : undefined,
    waitingOn: orderWaitingOn(o as TodayOrder, stage),
    since: stageSince(stage, o as TodayOrder, sentQuote ? latestSentAt(sentQuote.lines) : null),
    searchKeys: [
      o.orderNumber,
      o.projectName,
      o.billingName,
      o.customer?.name,
      o.billingCompany,
      o.customer?.company,
      o.contactEmail,
      o.customer?.email,
      o.status,
      ...items.flatMap((item) => [
        item.fileName,
        item.materialName,
        item.jobItem?.material?.name,
        item.processName,
        item.jobItem?.processName,
        item.color,
        item.jobItem?.color,
      ]),
      ...(quote?.lines ?? []).map(quoteLineName),
    ],
  };
}

function walkInRow(q: QuoteRow): RequestRow {
  const stage = staffQuoteStage(q.lines);
  const statuses = new Set(q.lines.map((l) => l.status));
  const unpricedParts = q.lines.filter((l) => !priced(l.calculatedPrice)).length;
  return {
    key: q.key,
    number: `QI-${q.lines[0].id.slice(0, 8).toUpperCase()}`,
    origin: `Walk-in · ${q.title}`,
    href: q.href,
    customerName: q.customer?.name || '—',
    customerCompany: q.customer?.company || '',
    parts: q.lines.length,
    unpricedParts,
    total: unpricedParts === q.lines.length ? null : q.total,
    stage,
    status: statuses.size === 1 ? q.lines[0].status : undefined,
    waitingOn: STAGE_INFO[stage].waitingOn,
    since: stage === 'quote_sent' ? latestSentAt(q.lines) ?? q.updatedAt : q.updatedAt,
    searchKeys: [
      q.title,
      q.customer?.name,
      q.customer?.company,
      q.customer?.email,
      ...q.lines.flatMap((l) => [quoteLineName(l), l.material?.name]),
    ],
  };
}

function Skeleton() {
  return (
    <div className="card-industrial divide-y divide-border" role="status" aria-busy="true" aria-label="Loading orders and quotes">
      {[0, 1, 2, 3, 4].map((i) => (
        <div key={i} className="flex items-center gap-4 px-4 py-4">
          <div className="h-3 w-28 rounded bg-muted animate-pulse" />
          <div className="h-3 w-40 rounded bg-muted animate-pulse" />
          <div className="h-3 flex-1 rounded bg-muted animate-pulse" />
          <div className="h-5 w-24 rounded-full bg-muted animate-pulse" />
        </div>
      ))}
    </div>
  );
}

function Notice({ children, testId }: { children: ReactNode; testId?: string }) {
  return (
    <div className="card-industrial p-8 text-center text-sm text-muted-foreground" data-testid={testId}>
      {children}
    </div>
  );
}

export default function InternalOrdersList() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  // The selected tab is in the URL. Old links (?filter=… on Orders and All
  // Quotes, ?status=…) land on the tab that now holds those requests.
  const legacy = searchParams.get('filter') ?? searchParams.get('status');
  const stageParam = searchParams.get('stage');
  const tab: StageTab =
    stageParam && (STAGE_TABS as readonly string[]).includes(stageParam)
      ? (stageParam as StageTab)
      : tabForLegacyFilter(legacy) ?? 'open';
  const includeNotSubmitted =
    searchParams.get('include') === 'not_submitted' || legacy === 'awaiting_checkout' || legacy === 'model_confirmed';
  const waitingParam = searchParams.get('waiting');
  const waitingOn = WAITING_CHIPS.includes(waitingParam as WaitingOn) ? (waitingParam as WaitingOn) : null;

  const setParams = (next: { stage?: StageTab; include?: boolean; waiting?: WaitingOn | null }) => {
    const stage = next.stage ?? tab;
    const include = next.include ?? includeNotSubmitted;
    const waiting = next.waiting === undefined ? waitingOn : next.waiting;
    const params: Record<string, string> = {};
    if (stage !== 'open') params.stage = stage;
    if (include) params.include = 'not_submitted';
    if (waiting) params.waiting = waiting;
    setSearchParams(params);
  };

  // The same queries (and cache) as Today: every open order, the canonical
  // needs-a-quote list, recent orders for the closed ones, staff quotes, and
  // the carts nobody has checked out.
  const workQueueQuery = useWorkQueueOrdersQuery();
  const ordersQuery = useOrdersQuery();
  const needsQuoteQuery = useNeedsQuoteOrdersQuery();
  const awaitingQuery = useAwaitingCheckoutOrdersQuery();
  const quotesQuery = useQuotesQuery();
  // Walk-in quotes staff saved but haven't sent: the default quotes list
  // leaves them out (isStaffWalkInDraft says why), so they come from here.
  const draftsQuery = useQuotesQuery(true);

  const { rows, cartCount } = useMemo(() => {
    const byId = new Map<string, ListOrder>();
    const add = (list: unknown, overwrite: boolean) => {
      for (const o of (Array.isArray(list) ? list : []) as ListOrder[]) {
        if (o?.id && (overwrite || !byId.has(o.id))) byId.set(o.id, o);
      }
    };
    add(ordersQuery.data, true);
    add(workQueueQuery.data?.orders, true);
    add(needsQuoteQuery.data, false);
    add(awaitingQuery.data, false);

    const lines = (quotesQuery.data || []) as QuoteLine[];
    const seen = new Set(lines.map((l) => l.id));
    const staffDrafts = ((draftsQuery.data || []) as QuoteLine[]).filter((l) => isStaffWalkInDraft(l) && !seen.has(l.id));
    const quoteRows = groupQuoteLines([...lines, ...staffDrafts]);
    const quoteForOrder = new Map(quoteRows.filter((r) => r.kind === 'order').map((r) => [r.key, r]));
    const all: RequestRow[] = [...byId.values()].map((o) => orderRow(o, quoteForOrder.get(`order:${o.id}`)));
    // A quote on an order is that order's row; only the rest are walk-ins.
    for (const q of quoteRows) if (q.kind !== 'order' && q.lines.length > 0) all.push(walkInRow(q));
    return { rows: byWaitingThenAge(all), cartCount: all.filter((r) => r.stage === 'awaiting_checkout').length };
  }, [ordersQuery.data, workQueueQuery.data, needsQuoteQuery.data, awaitingQuery.data, quotesQuery.data, draftsQuery.data]);

  // Which queries each count depends on. If the needs-a-quote list fails, the
  // open orders hold the same orders (Today does the same).
  const workQ: QueryState = workQueueQuery;
  const needsQuoteQ: QueryState = {
    isLoading: needsQuoteQuery.isLoading || (!!needsQuoteQuery.isError && workQueueQuery.isLoading),
    isError: !!needsQuoteQuery.isError && !!workQueueQuery.isError,
  };
  const deps: Record<StageTab, QueryState[]> = {
    open: [workQ, quotesQuery, draftsQuery, ...(includeNotSubmitted ? [awaitingQuery] : [])],
    needs_quote: [needsQuoteQ, quotesQuery, draftsQuery],
    quote_sent: [workQ, quotesQuery],
    awaiting_payment: [workQ],
    ready_for_production: [workQ],
    in_production: [workQ],
    shipped: [workQ],
    closed: [ordersQuery, quotesQuery],
  };
  const state = (qs: QueryState[]) =>
    qs.some((q) => q.isError) ? 'error' : qs.some((q) => q.isLoading) ? 'loading' : 'ready';
  const countText = (n: number, qs: QueryState[]) => {
    const s = state(qs);
    return s === 'error' ? '?' : s === 'loading' ? '–' : String(n);
  };

  const sources: { q: QueryState; name: string }[] = [
    { q: workQueueQuery, name: 'open orders' },
    { q: ordersQuery, name: 'recent orders' },
    { q: quotesQuery, name: 'staff quotes' },
    { q: draftsQuery, name: 'unsent staff quotes' },
    // Only when the open orders can't stand in for it.
    { q: needsQuoteQ.isError ? needsQuoteQuery : {}, name: 'the needs-a-quote list' },
    { q: awaitingQuery, name: 'carts awaiting checkout' },
  ];
  const failed = sources.filter((f) => f.q.isError);
  const retry = () => failed.forEach((f) => f.q.refetch?.());

  const tabCount = (t: StageTab) => rows.filter((r) => stageInTab(r.stage, t, includeNotSubmitted)).length;
  const tabRows = rows.filter(
    (r) => stageInTab(r.stage, tab, includeNotSubmitted) && (!waitingOn || r.waitingOn === waitingOn)
  );
  const tabState = state(deps[tab]);
  const everything: QueryState[] = [workQueueQuery, ordersQuery, needsQuoteQuery, awaitingQuery, quotesQuery, draftsQuery];
  const firstRun = state(everything) === 'ready' && rows.length === 0;

  const columns: DataTableColumn<RequestRow>[] = [
    {
      key: 'request',
      header: 'Order / quote',
      className: 'px-2',
      render: (r) => (
        <>
          <Link
            to={r.href}
            onClick={(e) => e.stopPropagation()}
            className="font-mono text-sm font-semibold text-foreground hover:text-primary whitespace-nowrap"
          >
            {r.number}
          </Link>
          <p className="text-xs text-muted-foreground max-w-[9rem] truncate" title={r.origin}>{r.origin}</p>
        </>
      ),
    },
    {
      key: 'customer',
      header: 'Customer',
      className: 'px-2',
      render: (r) => (
        <>
          {/* A long name or company is cut with an ellipsis (full text on
              hover), so it never widens the table. */}
          <p className="text-sm font-medium text-foreground max-w-[11rem] truncate" title={r.customerName}>{r.customerName}</p>
          {r.customerCompany && (
            <p className="text-xs text-muted-foreground max-w-[11rem] truncate" title={r.customerCompany}>{r.customerCompany}</p>
          )}
        </>
      ),
    },
    {
      key: 'parts',
      header: 'Parts',
      className: 'px-2 whitespace-nowrap',
      render: (r) => (
        <>
          <p className="text-sm text-foreground">{r.parts}</p>
          {r.unpricedParts > 0 && (
            <p className="text-xs text-amber-700 dark:text-amber-400">
              {r.unpricedParts} need{r.unpricedParts === 1 ? 's' : ''} a quote
            </p>
          )}
        </>
      ),
    },
    {
      key: 'total',
      header: 'Total',
      align: 'right',
      className: 'px-2 whitespace-nowrap',
      render: (r) =>
        r.total === null ? (
          <span className="text-muted-foreground" title="No part is priced yet">—</span>
        ) : (
          <>
            <span className="font-mono font-semibold text-foreground">{formatINR(r.total, false)}</span>
            {r.unpricedParts > 0 && <p className="text-xs text-muted-foreground">so far</p>}
          </>
        ),
    },
    {
      key: 'stage',
      header: 'Stage',
      className: 'px-2 whitespace-nowrap',
      // Who has to act next sits under the pill, not in a column of its own:
      // it keeps the table inside a 1280 px screen.
      render: (r) => (
        <>
          <RequestStagePill stage={r.stage} status={r.status} />
          {r.waitingOn && (
            <p className="mt-1 text-xs text-muted-foreground" data-testid="waiting-on">
              Waiting on {WAITING_LABELS[r.waitingOn].toLowerCase()}
            </p>
          )}
        </>
      ),
    },
    {
      key: 'since',
      header: 'In stage',
      className: 'px-2',
      render: (r) => (
        <span
          className="text-sm text-muted-foreground tabular-nums whitespace-nowrap"
          title={r.since ? `Since about ${formatDate(r.since)}. ${SINCE_HINT}` : SINCE_HINT}
        >
          {waitedFor(r.since) || '—'}
        </span>
      ),
    },
    {
      key: 'action',
      header: '',
      align: 'right',
      className: 'px-2',
      render: (r) => {
        const action = STAGE_INFO[r.stage].action;
        if (!action) return null;
        return (
          <Link
            to={r.href}
            onClick={(e) => e.stopPropagation()}
            className="btn-secondary px-2.5 py-1.5 text-xs inline-flex items-center whitespace-nowrap"
            aria-label={`${ACTION_LABELS[action]} for ${r.number}`}
          >
            {ACTION_LABELS[action]}
          </Link>
        );
      },
    },
  ];

  const tabLabel = TAB_LABELS[tab];
  const emptyMessage = waitingOn
    ? `No requests in the ${tabLabel} tab are waiting on ${WAITING_LABELS[waitingOn].toLowerCase()}.`
    : `No requests in the ${tabLabel} tab right now.`;

  return (
    <div className="space-y-5">
      <PageHeader
        icon={Package}
        title="Orders & quotes"
        subtitle="One row per request, from submission to delivery"
        actions={
          <Link to="/dashboard/quote/new" className="btn-primary">
            <Plus className="h-4 w-4" aria-hidden /> New quote
          </Link>
        }
      />

      {failed.length > 0 && (
        <div
          role="alert"
          data-testid="orders-load-error"
          className="card-industrial p-4 flex flex-wrap items-center justify-between gap-3 text-destructive"
        >
          <p className="text-sm flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden />
            Couldn't load {failed.map((f) => f.name).join(', ')}. Counts that depend on {failed.length === 1 ? 'it' : 'them'} show “?”.
          </p>
          <button type="button" onClick={retry} className="btn-secondary px-3 py-1.5 text-sm inline-flex items-center gap-1">
            <RotateCw className="h-3.5 w-3.5" aria-hidden /> Try again
          </button>
        </div>
      )}

      <div role="tablist" aria-label="Stage" className="flex overflow-x-auto border-b border-border">
        {STAGE_TABS.map((t) => {
          const selected = t === tab;
          return (
            <button
              key={t}
              type="button"
              role="tab"
              aria-selected={selected}
              data-testid={`tab-${t}`}
              onClick={() => setParams({ stage: t })}
              className={cn(
                'inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap border-b-2 px-2.5 py-2 text-sm transition-colors',
                selected ? 'border-primary font-semibold text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground'
              )}
            >
              {TAB_LABELS[t]}
              <span className="font-mono text-xs tabular-nums" data-testid={`tab-count-${t}`}>
                {countText(tabCount(t), deps[t])}
              </span>
            </button>
          );
        })}
      </div>

      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <div className="flex items-center gap-2" role="group" aria-label="Waiting on">
          <span className="text-sm text-muted-foreground">Waiting on:</span>
          {WAITING_CHIPS.map((w) => {
            const on = waitingOn === w;
            return (
              <button
                key={w}
                type="button"
                aria-pressed={on}
                data-testid={`waiting-${w}`}
                onClick={() => setParams({ waiting: on ? null : w })}
                className={cn(
                  'rounded-full border px-3 py-1 text-xs font-medium transition-colors',
                  on ? 'border-primary bg-primary/10 text-primary' : 'border-border text-muted-foreground hover:text-foreground'
                )}
              >
                {WAITING_LABELS[w]}
              </button>
            );
          })}
        </div>
        <label className="flex items-center gap-2 text-sm text-muted-foreground cursor-pointer hover:text-foreground">
          <input
            type="checkbox"
            data-testid="include-not-submitted"
            className="w-4 h-4 rounded border-border bg-card text-primary focus:ring-primary focus:ring-offset-background"
            checked={includeNotSubmitted}
            onChange={(e) => setParams({ include: e.target.checked })}
          />
          Include not submitted ({countText(cartCount, [awaitingQuery])})
        </label>
      </div>

      {firstRun ? (
        <Notice testId="orders-first-run">
          <p className="font-medium text-foreground">No orders or quotes yet</p>
          <p className="mt-1">Customer orders and the quotes you build show here, one row each.</p>
          <Link to="/dashboard/quote/new" className="btn-primary mt-4 inline-flex">
            <Plus className="h-4 w-4" aria-hidden /> New quote
          </Link>
        </Notice>
      ) : tabState === 'loading' ? (
        <Skeleton />
      ) : tabState === 'error' && tabRows.length === 0 ? (
        <Notice testId="orders-tab-error">This tab couldn't be loaded, so it may not be empty. Try again above.</Notice>
      ) : (
        <DataTable
          columns={columns}
          data={tabRows}
          getRowKey={(r) => r.key}
          onRowClick={(r) => navigate(r.href)}
          emptyMessage={emptyMessage}
          searchPlaceholder="Search by order no., customer, company or part..."
          searchKeys={(r) => [r.number, r.customerName, r.customerCompany, ...r.searchKeys]}
        />
      )}
    </div>
  );
}
