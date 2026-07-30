import { Link } from 'react-router-dom';
import { useCustomerJobStore } from '@/store/customerJobStore';
import {
  FileText,
  Clock,
  CheckCircle,
  XCircle,
  ArrowRight,
  Calendar,
  Package,
} from 'lucide-react';
import { cn } from '@/lib/utils';

// Mock quotes for demo
const mockQuotes = [
  {
    id: '1',
    quoteNumber: 'Q-2401-ABC1',
    items: [
      { id: '1', description: 'Bracket Assembly', quantity: 10, unitPrice: 450, totalPrice: 4500 },
      { id: '2', description: 'Housing Cover', quantity: 5, unitPrice: 1200, totalPrice: 6000 },
    ],
    subtotal: 10500,
    discount: 525,
    tax: 1795,
    total: 11770,
    validUntil: new Date(Date.now() + 15 * 24 * 60 * 60 * 1000),
    status: 'pending' as const,
    createdAt: new Date(Date.now() - 2 * 24 * 60 * 60 * 1000),
  },
  {
    id: '2',
    quoteNumber: 'Q-2401-DEF2',
    items: [
      { id: '1', description: 'Gear Assembly', quantity: 20, unitPrice: 350, totalPrice: 7000 },
    ],
    subtotal: 7000,
    discount: 0,
    tax: 1260,
    total: 8260,
    validUntil: new Date(Date.now() - 5 * 24 * 60 * 60 * 1000),
    status: 'expired' as const,
    createdAt: new Date(Date.now() - 35 * 24 * 60 * 60 * 1000),
  },
  {
    id: '3',
    quoteNumber: 'Q-2312-GHI3',
    items: [
      { id: '1', description: 'Custom Enclosure', quantity: 3, unitPrice: 2500, totalPrice: 7500 },
    ],
    subtotal: 7500,
    discount: 375,
    tax: 1282,
    total: 8407,
    validUntil: new Date(Date.now() + 25 * 24 * 60 * 60 * 1000),
    status: 'approved' as const,
    createdAt: new Date(Date.now() - 10 * 24 * 60 * 60 * 1000),
  },
];

const statusConfig = {
  pending: { label: 'Pending', color: 'bg-amber-500/10 text-amber-500', icon: Clock },
  approved: { label: 'Approved', color: 'bg-success/10 text-success', icon: CheckCircle },
  rejected: { label: 'Rejected', color: 'bg-destructive/10 text-destructive', icon: XCircle },
  expired: { label: 'Expired', color: 'bg-muted text-muted-foreground', icon: Clock },
};

export default function QuotesListPage() {
  const { quotes: storeQuotes } = useCustomerJobStore();

  // Combine store quotes with mock quotes
  const allQuotes = [...storeQuotes, ...mockQuotes];

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      {/* Header */}
      <div className="animate-fade-in">
        <div className="flex items-center gap-3 mb-1">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
            <FileText className="h-5 w-5 text-primary" />
          </div>
          <h1 className="text-3xl font-bold text-foreground">My Quotes</h1>
        </div>
        <p className="text-muted-foreground ml-[52px]">
          View and manage your quotes
        </p>
      </div>

      {/* Stats */}
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="card-industrial p-4">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-lg bg-amber-500/10 flex items-center justify-center">
              <Clock className="h-5 w-5 text-amber-500" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground">
                {allQuotes.filter((q) => q.status === 'pending').length}
              </p>
              <p className="text-sm text-muted-foreground">Pending</p>
            </div>
          </div>
        </div>
        <div className="card-industrial p-4">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-lg bg-success/10 flex items-center justify-center">
              <CheckCircle className="h-5 w-5 text-success" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground">
                {allQuotes.filter((q) => q.status === 'approved').length}
              </p>
              <p className="text-sm text-muted-foreground">Approved</p>
            </div>
          </div>
        </div>
        <div className="card-industrial p-4">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-lg bg-muted flex items-center justify-center">
              <FileText className="h-5 w-5 text-muted-foreground" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground">{allQuotes.length}</p>
              <p className="text-sm text-muted-foreground">Total</p>
            </div>
          </div>
        </div>
      </div>

      {/* Quotes List */}
      {allQuotes.length > 0 ? (
        <div className="card-industrial overflow-hidden">
          <div className="divide-y divide-border">
            {allQuotes.map((quote, index) => {
              const status = statusConfig[quote.status];
              const StatusIcon = status.icon;
              const isExpired =
                quote.status === 'pending' &&
                new Date(quote.validUntil) < new Date();
              const displayStatus = isExpired ? statusConfig.expired : status;
              const DisplayIcon = isExpired ? Clock : StatusIcon;

              return (
                <Link
                  key={quote.id}
                  to={`/quote/${quote.id}`}
                  className="flex items-center gap-4 p-4 hover:bg-muted/30 transition-colors animate-fade-in"
                  style={{ animationDelay: `${index * 50}ms` }}
                >
                  <div className="h-12 w-12 rounded-lg bg-muted flex items-center justify-center shrink-0">
                    <FileText className="h-5 w-5 text-muted-foreground" />
                  </div>

                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2">
                      <p className="font-mono text-sm font-medium text-foreground">
                        {quote.quoteNumber}
                      </p>
                      <span
                        className={cn(
                          'px-2 py-0.5 rounded-full text-[10px] font-medium flex items-center gap-1',
                          displayStatus.color
                        )}
                      >
                        <DisplayIcon className="h-3 w-3" />
                        {isExpired ? 'Expired' : displayStatus.label}
                      </span>
                    </div>
                    <p className="text-xs text-muted-foreground mt-0.5">
                      {quote.items.length} item{quote.items.length !== 1 ? 's' : ''} •
                      Created {new Date(quote.createdAt).toLocaleDateString()}
                    </p>
                  </div>

                  <div className="text-right">
                    <p className="font-mono font-semibold text-foreground">
                      ₹{quote.total.toLocaleString()}
                    </p>
                    <p className="text-xs text-muted-foreground flex items-center gap-1 justify-end">
                      <Calendar className="h-3 w-3" />
                      Valid until {new Date(quote.validUntil).toLocaleDateString()}
                    </p>
                  </div>

                  <ArrowRight className="h-4 w-4 text-muted-foreground" />
                </Link>
              );
            })}
          </div>
        </div>
      ) : (
        <div className="card-industrial p-8 text-center">
          <div className="mx-auto h-16 w-16 rounded-2xl bg-muted flex items-center justify-center mb-4">
            <FileText className="h-8 w-8 text-muted-foreground" />
          </div>
          <h3 className="text-lg font-semibold text-foreground">No quotes yet</h3>
          <p className="text-muted-foreground mt-1">
            You haven't received any quotes yet
          </p>
          <Link to="/upload" className="btn-primary mt-4 inline-flex">
            <Package className="h-4 w-4" />
            Upload Parts
          </Link>
        </div>
      )}
    </div>
  );
}

