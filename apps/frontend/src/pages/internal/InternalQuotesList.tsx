import { useState } from 'react';
import { Link } from 'react-router-dom';
import { FileText, Plus, ArrowRight, AlertCircle } from 'lucide-react';
import { useQuotesQuery } from '@/hooks/useInternalData';
import { PageHeader } from '@/components/shared/PageHeader';
import { DataTable, type DataTableColumn } from '@/components/shared/DataTable';

interface QuoteItem {
  id: string;
  customer: { name: string; company?: string; email: string } | null;
  order: { id: string; orderNumber: string } | null;
  // Present whenever this line item was built from a "Get Help"/needs_help
  // Project (quotes.py's list_quote_line_items already `include`s this
  // relation and _serialize_line_item already returns it — it just wasn't
  // in this component's own type or rendered as a column). A multi-part
  // customer Project produces one QuoteLineItem per part, each carrying the
  // same projectId, but with no visible link back to that grouping this
  // list showed them as unrelated one-off rows with no way to tell they
  // came from the same customer request.
  project: { id: string; name: string; status?: string } | null;
  calculatedPrice: number;
  taxAmount: number;
  shippingPrice: number;
  createdAt: string;
  material: { name: string } | null;
  quantity: number;
  status: string;
}

export default function InternalQuotesList() {
  const [showSelfServeDrafts, setShowSelfServeDrafts] = useState(false);

  // Shares its cache with InternalDashboard (same query key) — see
  // useInternalData.ts.
  const { data, isLoading: loading, error: queryError } = useQuotesQuery(showSelfServeDrafts);
  const quotes = (data || []) as QuoteItem[];
  const error = queryError ? (queryError as Error).message || 'Failed to load quote items' : null;

  const quoteNumber = (q: QuoteItem) => `QI-${q.id.slice(0, 8).toUpperCase()}`;

  const columns: DataTableColumn<QuoteItem>[] = [
    {
      key: 'id',
      header: 'Item ID',
      render: (q) => (
        <Link to={`/dashboard/quote/${q.id}`} className="font-mono text-sm font-medium text-foreground hover:text-primary">
          {quoteNumber(q)}
        </Link>
      ),
    },
    {
      key: 'customer',
      header: 'Customer',
      render: (q) => (
        <>
          <p className="text-sm font-medium text-foreground">{q.customer?.name || '—'}</p>
          <p className="text-xs text-muted-foreground">{q.customer?.company || q.customer?.email || ''}</p>
        </>
      ),
    },
    {
      key: 'material',
      header: 'Material',
      render: (q) => <span className="text-sm font-medium">{q.material?.name || '—'} (x{q.quantity})</span>,
    },
    {
      // Surfaces the grouping that already exists in the data
      // (QuoteLineItem.projectId / .orderId) but was previously invisible
      // here — every part of the same multi-part customer submission
      // showed up as an unrelated row with no way to tell they belonged
      // together.
      key: 'source',
      header: 'From',
      render: (q) =>
        q.project ? (
          <Link to={`/dashboard/projects/${q.project.id}`} className="text-xs text-primary hover:underline">
            Project: {q.project.name}
          </Link>
        ) : q.order ? (
          <Link to={`/dashboard/orders/${q.order.id}`} className="text-xs text-muted-foreground hover:text-primary hover:underline">
            Order {q.order.orderNumber}
          </Link>
        ) : (
          <span className="text-xs text-muted-foreground">—</span>
        ),
    },
    {
      key: 'total',
      header: 'Total Price',
      align: 'right',
      render: (q) => <span className="font-mono font-semibold text-foreground">₹{(q.calculatedPrice || 0).toLocaleString()}</span>,
    },
    {
      key: 'created',
      header: 'Created',
      render: (q) => <span className="text-sm text-muted-foreground">{new Date(q.createdAt).toLocaleDateString()}</span>,
    },
    {
      key: 'status',
      header: 'Status',
      render: (q) => {
        let badgeColor = 'bg-muted text-muted-foreground';
        if (q.status === 'draft') badgeColor = 'bg-amber-500/10 text-amber-500';
        if (q.status === 'sent') badgeColor = 'bg-blue-500/10 text-blue-500';
        if (q.status === 'accepted') badgeColor = 'bg-success/10 text-success';
        if (q.status === 'rejected') badgeColor = 'bg-destructive/10 text-destructive';
        
        return (
          <span className={`px-2 py-0.5 rounded-full text-[10px] font-medium capitalize ${badgeColor}`}>
            {q.status}
          </span>
        );
      },
    },
    {
      key: 'actions',
      header: '',
      render: (q) => (
        <Link to={`/dashboard/quote/${q.id}`} className="text-primary hover:underline text-sm">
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
        subtitle="Manage internal quotes"
        actions={
          <div className="flex items-center gap-4">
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
          <p className="text-2xl font-bold font-mono text-foreground">{quotes.length}</p>
          <p className="text-sm text-muted-foreground">Total Quote Items</p>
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
          data={quotes}
          getRowKey={(q) => q.id}
          loading={loading}
          loadingMessage="Loading quotes..."
          emptyMessage="No quotes found"
          searchPlaceholder="Search quotes..."
          searchKeys={(q) => [q.id, q.customer?.name, q.customer?.company]}
        />
      )}
    </div>
  );
}
