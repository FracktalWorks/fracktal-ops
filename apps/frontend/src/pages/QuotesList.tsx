import { MainLayout } from '@/components/layout/MainLayout';
import { mockRecentQuotes } from '@/lib/mockData';
import { Link } from 'react-router-dom';
import { cn } from '@/lib/utils';
import { FileText, Clock, CheckCircle, AlertCircle, Loader2, Plus, Search, Filter } from 'lucide-react';

const statusConfig = {
  uploading: { icon: Loader2, label: 'Uploading', className: 'text-muted-foreground bg-muted' },
  slicing: { icon: Loader2, label: 'Slicing', className: 'text-warning bg-warning/10' },
  pricing: { icon: Clock, label: 'Pricing', className: 'text-primary bg-primary/10' },
  ready: { icon: CheckCircle, label: 'Ready', className: 'text-success bg-success/10' },
  error: { icon: AlertCircle, label: 'Error', className: 'text-destructive bg-destructive/10' },
};

export default function QuotesList() {
  return (
    <MainLayout>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-3xl font-bold text-foreground">Quotes</h1>
            <p className="mt-1 text-muted-foreground">
              Manage and track all your quotes
            </p>
          </div>
          <Link to="/quote/new" className="btn-primary">
            <Plus className="h-4 w-4" />
            New Quote
          </Link>
        </div>

        {/* Filters */}
        <div className="flex gap-4">
          <div className="relative flex-1 max-w-md">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <input
              type="text"
              placeholder="Search quotes..."
              className="input-field pl-10"
            />
          </div>
          <button className="btn-secondary">
            <Filter className="h-4 w-4" />
            Filters
          </button>
        </div>

        {/* Quotes Table */}
        <div className="card-industrial overflow-hidden">
          <table className="w-full">
            <thead>
              <tr className="border-b border-border bg-muted/50">
                <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                  File
                </th>
                <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                  Quantity
                </th>
                <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                  Status
                </th>
                <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                  Price
                </th>
                <th className="px-6 py-4 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
                  Created
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {mockRecentQuotes.map((quote) => {
                const status = statusConfig[quote.status];
                const StatusIcon = status.icon;

                return (
                  <tr
                    key={quote.id}
                    className="hover:bg-muted/30 transition-colors cursor-pointer"
                  >
                    <td className="px-6 py-4">
                      <div className="flex items-center gap-3">
                        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-secondary">
                          <FileText className="h-5 w-5 text-muted-foreground" />
                        </div>
                        <div>
                          <p className="font-mono font-medium text-foreground">
                            {quote.fileName}
                          </p>
                          <p className="text-xs text-muted-foreground">
                            {(quote.fileSize / (1024 * 1024)).toFixed(2)} MB
                          </p>
                        </div>
                      </div>
                    </td>
                    <td className="px-6 py-4">
                      <span className="font-mono text-foreground">{quote.quantity}</span>
                    </td>
                    <td className="px-6 py-4">
                      <div className={cn('inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium', status.className)}>
                        <StatusIcon className={cn('h-3 w-3', quote.status === 'slicing' && 'animate-spin')} />
                        {status.label}
                      </div>
                    </td>
                    <td className="px-6 py-4">
                      {quote.pricing ? (
                        <span className="font-mono font-semibold text-foreground">
                          ₹{quote.pricing.totalPrice.toLocaleString()}
                        </span>
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )}
                    </td>
                    <td className="px-6 py-4 text-sm text-muted-foreground">
                      {new Date(quote.createdAt).toLocaleDateString()}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </MainLayout>
  );
}
