import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { FileText, Plus, ArrowRight, AlertCircle } from 'lucide-react';
import { getAuthHeaders } from '@/lib/api';
import { PageHeader } from '@/components/shared/PageHeader';
import { DataTable, type DataTableColumn } from '@/components/shared/DataTable';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

interface QuoteItem {
  id: string;
  customer: { name: string; company?: string; email: string } | null;
  order: { orderNumber: string } | null;
  calculatedPrice: number;
  taxAmount: number;
  shippingPrice: number;
  createdAt: string;
  material: { name: string } | null;
  quantity: number;
}

export default function InternalQuotesList() {
  const [quotes, setQuotes] = useState<QuoteItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const fetchQuotes = async () => {
      try {
        setLoading(true);
        const res = await fetch(`${BACKEND}/api/quotes/?limit=200`, {
          headers: getAuthHeaders(),
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        setQuotes(data.quotes || []);
      } catch (err: any) {
        setError(err.message || 'Failed to load quote items');
      } finally {
        setLoading(false);
      }
    };
    fetchQuotes();
  }, []);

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
          <Link to="/dashboard/quote/new" className="btn-primary group">
            <Plus className="h-4 w-4" />
            New Quote
            <ArrowRight className="h-4 w-4 opacity-0 -ml-2 group-hover:opacity-100 group-hover:ml-0 transition-all" />
          </Link>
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
