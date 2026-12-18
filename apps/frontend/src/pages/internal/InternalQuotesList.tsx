import { useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { FileText, Plus, ArrowRight, AlertCircle, ChevronDown, ChevronRight } from 'lucide-react';
import { useNeedsQuoteOrdersQuery, useQuotesQuery } from '@/hooks/useInternalData';
import { PageHeader } from '@/components/shared/PageHeader';
import { DataTable, type DataTableColumn } from '@/components/shared/DataTable';
import { ReviewStageBadge, NEEDS_QUOTE } from '@/components/internal/ReviewStageBadge';
import { buildNeedsQuoteRows, groupQuoteLines, quoteLineName, REVIEW_STAGES, type QuoteLine, type QuoteRow } from '@/lib/quoteRows';
import { formatINR } from '@/lib/money';

const STATUS_BADGE: Record<string, string> = {
  draft: 'bg-amber-500/10 text-amber-700 dark:text-amber-500',
  sent: 'bg-blue-500/10 text-blue-500',
  accepted: 'bg-success/10 text-success',
  rejected: 'bg-destructive/10 text-destructive',
};

const KIND_LABEL: Record<QuoteRow['kind'], string> = {
  project: 'Project',
  order: 'Order',
  quote: 'Staff quote',
  line: 'Single part',
};

function StatusBadge({ status }: { status: string }) {
  return (
    <span className={`px-2 py-0.5 rounded-full text-[10px] font-medium capitalize ${STATUS_BADGE[status] || 'bg-muted text-muted-foreground'}`}>
      {status}
    </span>
  );
}

export default function InternalQuotesList() {
  const [showSelfServeDrafts, setShowSelfServeDrafts] = useState(false);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  // The dashboard's "needs a quote" banner links here (#433).
  const [searchParams, setSearchParams] = useSearchParams();
  const onlyNeedsQuote = searchParams.get('filter') === NEEDS_QUOTE;

  // Shares its cache with InternalDashboard (same query key) — see
  // useInternalData.ts.
  const { data, isLoading: quotesLoading, error: quotesError } = useQuotesQuery(showSelfServeDrafts);
  const {
    data: needsQuoteOrdersData,
    isLoading: needsQuoteLoading,
    error: needsQuoteError,
  } = useNeedsQuoteOrdersQuery(onlyNeedsQuote);
  const lines = (data || []) as QuoteLine[];
  // One row per order / project / staff quote, not one per model (lib/quoteRows.ts).
  const allRows = useMemo(() => groupQuoteLines(lines), [lines]);
  const rows = useMemo(
    () => (onlyNeedsQuote ? buildNeedsQuoteRows(needsQuoteOrdersData, allRows) : allRows),
    [onlyNeedsQuote, needsQuoteOrdersData, allRows]
  );
  const loading = quotesLoading || (onlyNeedsQuote && needsQuoteLoading);
  const queryError = quotesError || (onlyNeedsQuote ? needsQuoteError : null);
  const partsQuoted = useMemo(
    () => rows.reduce((sum, r) => sum + r.lines.length, 0),
    [rows]
  );
  const error = queryError ? (queryError as Error).message || 'Failed to load quote items' : null;

  const toggle = (key: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  const columns: DataTableColumn<QuoteRow>[] = [
    {
      key: 'request',
      header: 'Request',
      render: (r) => (
        <div>
          <Link to={r.href} className="text-sm font-medium text-foreground hover:text-primary">
            {r.title}
          </Link>
          <p className="text-[11px] text-muted-foreground">
            {r.kind === 'order' && r.title !== `Order ${r.orderNumber}` ? `Order ${r.orderNumber}` : KIND_LABEL[r.kind]}
          </p>
        </div>
      ),
    },
    {
      key: 'customer',
      header: 'Customer',
      render: (r) => (
        <>
          <p className="text-sm font-medium text-foreground">{r.customer?.name || '—'}</p>
          <p className="text-xs text-muted-foreground">{r.customer?.company || r.customer?.email || ''}</p>
        </>
      ),
    },
    {
      key: 'parts',
      header: 'Parts',
      render: (r) => {
        const open = expanded.has(r.key);
        return (
          <div>
            <button
              type="button"
              onClick={() => toggle(r.key)}
              aria-expanded={open}
              className="inline-flex items-center gap-1 text-sm text-foreground hover:text-primary"
            >
              {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
              {r.lines.length} {r.lines.length === 1 ? 'part' : 'parts'}
            </button>
            {open && (
              <ul className="mt-2 space-y-1.5 border-l border-border pl-3">
                {r.lines.map((l) => (
                  <li key={l.id} className="text-xs">
                    <Link to={`/dashboard/quote/${l.id}`} className="font-medium text-foreground hover:text-primary">
                      {quoteLineName(l)}
                    </Link>
                    <span className="text-muted-foreground">
                      {' '}· {l.material?.name || '—'} ×{l.quantity} · {formatINR(((l.calculatedPrice || 0) * (l.quantity || 1)), false)}
                    </span>{' '}
                    <StatusBadge status={l.status} />
                  </li>
                ))}
                {r.superseded > 0 && (
                  <li className="text-[11px] text-muted-foreground">
                    Replaces the customer's own {r.superseded === 1 ? 'price' : `${r.superseded} prices`} from their submission
                  </li>
                )}
              </ul>
            )}
          </div>
        );
      },
    },
    {
      key: 'total',
      header: 'Total',
      align: 'right',
      render: (r) => <span className="font-mono font-semibold text-foreground">{formatINR(r.total, false)}</span>,
    },
    {
      key: 'updated',
      header: 'Last activity',
      render: (r) => <span className="text-sm text-muted-foreground">{new Date(r.updatedAt).toLocaleDateString()}</span>,
    },
    {
      key: 'status',
      header: 'Status',
      render: (r) =>
        REVIEW_STAGES.includes(r.status) ? (
          <ReviewStageBadge stage={r.status} className="px-2 py-0.5 text-[10px]" />
        ) : r.mixedStatus ? (
          <span className="text-xs text-muted-foreground">{r.status}</span>
        ) : (
          <StatusBadge status={r.status} />
        ),
    },
    {
      key: 'actions',
      header: '',
      render: (r) => (
        <Link to={r.href} className="text-primary hover:underline text-sm">
          View
        </Link>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        icon={FileText}
        title="All Quotes"
        subtitle="One row per customer request: a project, an order or a staff quote"
        actions={
          <div className="flex items-center gap-4">
            <label className="flex items-center gap-2 text-sm cursor-pointer hover:text-primary transition-colors text-muted-foreground">
              <input
                type="checkbox"
                data-testid="filter-needs-quote"
                className="w-4 h-4 rounded border-border bg-card text-primary focus:ring-primary focus:ring-offset-background"
                checked={onlyNeedsQuote}
                onChange={(e) => setSearchParams(e.target.checked ? { filter: NEEDS_QUOTE } : {})}
              />
              Needs a quote only
            </label>
            <label className="flex items-center gap-2 text-sm cursor-pointer hover:text-primary transition-colors text-muted-foreground">
              <input
                type="checkbox"
                className="w-4 h-4 rounded border-border bg-card text-primary focus:ring-primary focus:ring-offset-background"
                checked={showSelfServeDrafts}
                onChange={(e) => setShowSelfServeDrafts(e.target.checked)}
              />
              Show self-serve drafts
            </label>
            <Link to="/dashboard/quote/new" className="btn-primary group">
              <Plus className="h-4 w-4" />
              New Quote
              <ArrowRight className="h-4 w-4 opacity-0 -ml-2 group-hover:opacity-100 group-hover:ml-0 transition-all" />
            </Link>
          </div>
        }
      />

      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <div className="card-industrial p-4 flex flex-col justify-center">
          <p data-testid="quotes-requests-count" className="text-2xl font-bold font-mono text-foreground">{rows.length}</p>
          <p className="text-sm text-muted-foreground">Requests</p>
        </div>
        <div className="card-industrial p-4 flex flex-col justify-center">
          <p data-testid="quotes-parts-quoted" className="text-2xl font-bold font-mono text-foreground">{partsQuoted}</p>
          <p className="text-sm text-muted-foreground">Parts quoted</p>
        </div>
      </div>

      {!loading && error && (
        <div className="card-industrial p-6 flex items-center gap-3 text-destructive">
          <AlertCircle className="h-5 w-5 shrink-0" />
          <p className="text-sm">{error}</p>
        </div>
      )}

      {!error && (
        <DataTable
          columns={columns}
          data={rows}
          getRowKey={(r) => r.key}
          loading={loading}
          loadingMessage="Loading quotes..."
          emptyMessage="No quotes found"
          searchPlaceholder="Search by project, customer or part..."
          searchKeys={(r) => [r.title, r.customer?.name, r.customer?.company, r.customer?.email, ...r.lines.map(quoteLineName)]}
        />
      )}
    </div>
  );
}
