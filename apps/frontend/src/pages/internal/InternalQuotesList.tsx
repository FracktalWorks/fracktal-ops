import { Link } from 'react-router-dom';
import { useInternalQuoteStore } from '@/store/internalQuoteStore';
import {
  FileText,
  Clock,
  CheckCircle,
  XCircle,
  Send,
  Plus,
  ArrowRight,
  Search,
  Filter,
} from 'lucide-react';
import { cn } from '@/lib/utils';

// Mock quotes for demo
const mockQuotes = [
  {
    id: '1',
    quoteNumber: 'Q-2401-ABC1',
    status: 'pending_review' as const,
    customer: { name: 'John Smith', company: 'ACME Corp', email: 'john@acme.com' },
    items: [],
    customLineItems: [],
    subtotal: 12500,
    discount: 625,
    discountPercent: 5,
    tax: 2137,
    total: 14012,
    margin: 4375,
    marginPercent: 35,
    createdBy: 'Sales User 1',
    createdAt: new Date(Date.now() - 2 * 60 * 60 * 1000),
    updatedAt: new Date(),
    validUntil: new Date(Date.now() + 30 * 24 * 60 * 60 * 1000),
    revisions: [],
  },
  {
    id: '2',
    quoteNumber: 'Q-2401-DEF2',
    status: 'draft' as const,
    customer: { name: 'Jane Doe', company: 'TechStart', email: 'jane@techstart.com' },
    items: [],
    customLineItems: [],
    subtotal: 8200,
    discount: 0,
    discountPercent: 0,
    tax: 1476,
    total: 9676,
    margin: 2870,
    marginPercent: 35,
    createdBy: 'Sales User 2',
    createdAt: new Date(Date.now() - 5 * 60 * 60 * 1000),
    updatedAt: new Date(),
    validUntil: new Date(Date.now() + 30 * 24 * 60 * 60 * 1000),
    revisions: [],
  },
  {
    id: '3',
    quoteNumber: 'Q-2401-GHI3',
    status: 'sent' as const,
    customer: { name: 'Bob Wilson', company: 'MegaCorp', email: 'bob@megacorp.com' },
    items: [],
    customLineItems: [],
    subtotal: 45000,
    discount: 4500,
    discountPercent: 10,
    tax: 7290,
    total: 47790,
    margin: 15750,
    marginPercent: 35,
    createdBy: 'Sales User 1',
    createdAt: new Date(Date.now() - 24 * 60 * 60 * 1000),
    updatedAt: new Date(),
    validUntil: new Date(Date.now() + 25 * 24 * 60 * 60 * 1000),
    revisions: [],
    sentAt: new Date(Date.now() - 12 * 60 * 60 * 1000),
  },
];

const statusConfig = {
  draft: { label: 'Draft', color: 'bg-muted text-muted-foreground', icon: FileText },
  pending_review: { label: 'Pending Review', color: 'bg-amber-500/10 text-amber-500', icon: Clock },
  approved: { label: 'Approved', color: 'bg-blue-500/10 text-blue-500', icon: CheckCircle },
  sent: { label: 'Sent', color: 'bg-purple-500/10 text-purple-500', icon: Send },
  accepted: { label: 'Accepted', color: 'bg-success/10 text-success', icon: CheckCircle },
  rejected: { label: 'Rejected', color: 'bg-destructive/10 text-destructive', icon: XCircle },
  expired: { label: 'Expired', color: 'bg-muted text-muted-foreground', icon: Clock },
};

export default function InternalQuotesList() {
  const { internalQuotes } = useInternalQuoteStore();

  // Combine store quotes with mock quotes
  const allQuotes = [...internalQuotes, ...mockQuotes];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="animate-fade-in">
          <div className="flex items-center gap-3 mb-1">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <FileText className="h-5 w-5 text-primary" />
            </div>
            <h1 className="text-3xl font-bold text-foreground">All Quotes</h1>
          </div>
          <p className="text-muted-foreground ml-[52px]">
            Manage internal quotes
          </p>
        </div>
        <Link to="/internal/quote/new" className="btn-primary group">
          <Plus className="h-4 w-4" />
          New Quote
          <ArrowRight className="h-4 w-4 opacity-0 -ml-2 group-hover:opacity-100 group-hover:ml-0 transition-all" />
        </Link>
      </div>

      {/* Filters */}
      <div className="flex gap-4">
        <div className="flex-1 relative">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search quotes..."
            className="input-field pl-10"
          />
        </div>
        <button className="btn-secondary">
          <Filter className="h-4 w-4" />
          Filter
        </button>
      </div>

      {/* Stats */}
      <div className="grid gap-4 sm:grid-cols-4">
        <div className="card-industrial p-4">
          <p className="text-2xl font-bold text-foreground">{allQuotes.length}</p>
          <p className="text-sm text-muted-foreground">Total Quotes</p>
        </div>
        <div className="card-industrial p-4">
          <p className="text-2xl font-bold text-amber-500">
            {allQuotes.filter((q) => q.status === 'pending_review').length}
          </p>
          <p className="text-sm text-muted-foreground">Pending Review</p>
        </div>
        <div className="card-industrial p-4">
          <p className="text-2xl font-bold text-purple-500">
            {allQuotes.filter((q) => q.status === 'sent').length}
          </p>
          <p className="text-sm text-muted-foreground">Sent</p>
        </div>
        <div className="card-industrial p-4">
          <p className="text-2xl font-bold text-success">
            {allQuotes.filter((q) => q.status === 'accepted').length}
          </p>
          <p className="text-sm text-muted-foreground">Accepted</p>
        </div>
      </div>

      {/* Quotes Table */}
      <div className="card-industrial overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                  Quote
                </th>
                <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                  Customer
                </th>
                <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                  Status
                </th>
                <th className="text-right p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                  Total
                </th>
                <th className="text-right p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                  Margin
                </th>
                <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                  Created
                </th>
                <th className="p-4"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {allQuotes.map((quote, index) => {
                const status = statusConfig[quote.status];
                const StatusIcon = status.icon;

                return (
                  <tr
                    key={quote.id}
                    className="hover:bg-muted/30 transition-colors animate-fade-in"
                    style={{ animationDelay: `${index * 30}ms` }}
                  >
                    <td className="p-4">
                      <Link
                        to={`/internal/quote/${quote.id}`}
                        className="font-mono text-sm font-medium text-foreground hover:text-primary"
                      >
                        {quote.quoteNumber}
                      </Link>
                    </td>
                    <td className="p-4">
                      <div>
                        <p className="text-sm font-medium text-foreground">
                          {quote.customer.name}
                        </p>
                        <p className="text-xs text-muted-foreground">
                          {quote.customer.company}
                        </p>
                      </div>
                    </td>
                    <td className="p-4">
                      <span
                        className={cn(
                          'inline-flex items-center gap-1 px-2 py-1 rounded-full text-xs font-medium',
                          status.color
                        )}
                      >
                        <StatusIcon className="h-3 w-3" />
                        {status.label}
                      </span>
                    </td>
                    <td className="p-4 text-right">
                      <p className="font-mono font-semibold text-foreground">
                        ₹{quote.total.toLocaleString()}
                      </p>
                    </td>
                    <td className="p-4 text-right">
                      <p className="text-sm text-success">
                        {quote.marginPercent}%
                      </p>
                    </td>
                    <td className="p-4">
                      <p className="text-sm text-muted-foreground">
                        {new Date(quote.createdAt).toLocaleDateString()}
                      </p>
                    </td>
                    <td className="p-4">
                      <Link
                        to={`/internal/quote/${quote.id}`}
                        className="text-primary hover:underline text-sm"
                      >
                        View
                      </Link>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
