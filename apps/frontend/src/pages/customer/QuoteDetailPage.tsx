import { useParams, useNavigate, Link } from 'react-router-dom';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useUIStore } from '@/store/uiStore';
import {
  FileText,
  Package,
  Download,
  CheckCircle,
  XCircle,
  Clock,
  ArrowLeft,
  Calendar,
  DollarSign,
} from 'lucide-react';
import { cn } from '@/lib/utils';

// Mock quote data for demo
const mockQuotes = [
  {
    id: '1',
    quoteNumber: 'Q-2401-ABC1',
    items: [
      { id: '1', description: 'Bracket Assembly', fileName: 'bracket_v2.stl', quantity: 10, unitPrice: 450, totalPrice: 4500 },
      { id: '2', description: 'Housing Cover', fileName: 'housing.step', quantity: 5, unitPrice: 1200, totalPrice: 6000 },
    ],
    subtotal: 10500,
    discount: 525,
    tax: 1795,
    total: 11770,
    validUntil: new Date(Date.now() + 15 * 24 * 60 * 60 * 1000),
    status: 'pending' as const,
    createdAt: new Date(Date.now() - 2 * 24 * 60 * 60 * 1000),
    notes: 'Special pricing for bulk order. Valid for 30 days.',
  },
];

export default function QuoteDetailPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { quotes, approveQuote, rejectQuote } = useCustomerJobStore();
  const { addNotification } = useUIStore();

  // Try to find in store first, then use mock data
  let quote = quotes.find((q) => q.id === id);
  if (!quote) {
    quote = mockQuotes.find((q) => q.id === id);
  }

  if (!quote) {
    return (
      <div className="max-w-2xl mx-auto text-center py-16">
        <div className="mx-auto h-20 w-20 rounded-2xl bg-muted flex items-center justify-center mb-6">
          <FileText className="h-10 w-10 text-muted-foreground" />
        </div>
        <h1 className="text-2xl font-bold text-foreground">Quote Not Found</h1>
        <p className="text-muted-foreground mt-2">
          This quote doesn't exist or has expired
        </p>
        <button onClick={() => navigate('/quotes')} className="btn-primary mt-6">
          View All Quotes
        </button>
      </div>
    );
  }

  const isExpired = new Date(quote.validUntil) < new Date();
  const daysRemaining = Math.ceil(
    (new Date(quote.validUntil).getTime() - Date.now()) / (1000 * 60 * 60 * 24)
  );

  const handleApprove = () => {
    approveQuote(quote!.id);
    addNotification({
      type: 'success',
      title: 'Quote Approved',
      message: 'The quote has been approved. Our team will contact you shortly.',
    });
  };

  const handleReject = () => {
    rejectQuote(quote!.id);
    addNotification({
      type: 'info',
      title: 'Quote Rejected',
      message: 'The quote has been rejected.',
    });
    navigate('/quotes');
  };

  const statusConfig = {
    pending: { label: 'Pending Review', color: 'bg-amber-500/10 text-amber-500', icon: Clock },
    approved: { label: 'Approved', color: 'bg-success/10 text-success', icon: CheckCircle },
    rejected: { label: 'Rejected', color: 'bg-destructive/10 text-destructive', icon: XCircle },
    expired: { label: 'Expired', color: 'bg-muted text-muted-foreground', icon: Clock },
  };

  const status = isExpired && quote.status === 'pending' ? 'expired' : quote.status;
  const statusInfo = statusConfig[status];
  const StatusIcon = statusInfo.icon;

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="animate-fade-in">
          <Link
            to="/quotes"
            className="text-sm text-muted-foreground hover:text-foreground flex items-center gap-1 mb-2"
          >
            <ArrowLeft className="h-3 w-3" />
            Back to Quotes
          </Link>
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <FileText className="h-5 w-5 text-primary" />
            </div>
            <div>
              <div className="flex items-center gap-3">
                <h1 className="text-2xl font-bold text-foreground font-mono">
                  {quote.quoteNumber}
                </h1>
                <span
                  className={cn(
                    'px-3 py-1 rounded-full text-xs font-medium flex items-center gap-1',
                    statusInfo.color
                  )}
                >
                  <StatusIcon className="h-3 w-3" />
                  {statusInfo.label}
                </span>
              </div>
              <p className="text-sm text-muted-foreground">
                Created {new Date(quote.createdAt).toLocaleDateString()}
              </p>
            </div>
          </div>
        </div>

        <button className="btn-secondary">
          <Download className="h-4 w-4" />
          Download PDF
        </button>
      </div>

      {/* Validity warning */}
      {status === 'pending' && !isExpired && daysRemaining <= 7 && (
        <div className="p-4 rounded-lg bg-amber-500/10 border border-amber-500/20 flex items-center gap-3">
          <Clock className="h-5 w-5 text-amber-500" />
          <div>
            <p className="font-medium text-amber-500">Quote expires soon</p>
            <p className="text-sm text-amber-500/80">
              This quote is valid for {daysRemaining} more day{daysRemaining !== 1 ? 's' : ''}
            </p>
          </div>
        </div>
      )}

      {isExpired && (
        <div className="p-4 rounded-lg bg-destructive/10 border border-destructive/20 flex items-center gap-3">
          <XCircle className="h-5 w-5 text-destructive" />
          <div>
            <p className="font-medium text-destructive">Quote has expired</p>
            <p className="text-sm text-destructive/80">
              Please contact us for an updated quote
            </p>
          </div>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Quote Items */}
        <div className="lg:col-span-2 space-y-4">
          <div className="card-industrial overflow-hidden">
            <div className="p-4 border-b border-border">
              <h2 className="font-semibold text-foreground">
                Quote Items ({quote.items.length})
              </h2>
            </div>

            <div className="divide-y divide-border">
              {quote.items.map((item) => (
                <div key={item.id} className="p-4">
                  <div className="flex items-start gap-4">
                    <div className="h-12 w-12 rounded-lg bg-muted flex items-center justify-center shrink-0">
                      <Package className="h-5 w-5 text-muted-foreground" />
                    </div>
                    <div className="flex-1 min-w-0">
                      <p className="font-medium text-foreground">
                        {item.description}
                      </p>
                      {item.fileName && (
                        <p className="text-xs text-muted-foreground font-mono mt-0.5">
                          {item.fileName}
                        </p>
                      )}
                    </div>
                    <div className="text-right">
                      <p className="font-mono font-semibold text-foreground">
                        ₹{item.totalPrice.toLocaleString()}
                      </p>
                      <p className="text-xs text-muted-foreground">
                        ₹{item.unitPrice.toLocaleString()} × {item.quantity}
                      </p>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Notes */}
          {quote.notes && (
            <div className="card-industrial p-5">
              <h3 className="font-semibold text-foreground mb-2">Notes</h3>
              <p className="text-sm text-muted-foreground">{quote.notes}</p>
            </div>
          )}
        </div>

        {/* Summary & Actions */}
        <div className="space-y-4">
          <div className="card-industrial p-5 space-y-4 sticky top-6">
            <h2 className="font-semibold text-foreground">Quote Summary</h2>

            <div className="space-y-3 text-sm">
              <div className="flex justify-between">
                <span className="text-muted-foreground">Subtotal</span>
                <span className="font-mono text-foreground">
                  ₹{quote.subtotal.toLocaleString()}
                </span>
              </div>
              {quote.discount > 0 && (
                <div className="flex justify-between text-success">
                  <span>Discount</span>
                  <span className="font-mono">
                    -₹{quote.discount.toLocaleString()}
                  </span>
                </div>
              )}
              <div className="flex justify-between">
                <span className="text-muted-foreground">GST (18%)</span>
                <span className="font-mono text-foreground">
                  ₹{quote.tax.toLocaleString()}
                </span>
              </div>
            </div>

            <div className="pt-4 border-t border-border">
              <div className="flex justify-between items-center">
                <span className="font-semibold text-foreground">Total</span>
                <span className="font-mono font-bold text-2xl text-foreground">
                  ₹{quote.total.toLocaleString()}
                </span>
              </div>
            </div>

            {/* Validity */}
            <div className="flex items-center gap-2 text-sm text-muted-foreground pt-2">
              <Calendar className="h-4 w-4" />
              <span>
                Valid until {new Date(quote.validUntil).toLocaleDateString()}
              </span>
            </div>

            {/* Actions */}
            {status === 'pending' && !isExpired && (
              <div className="space-y-2 pt-4">
                <button onClick={handleApprove} className="w-full btn-primary">
                  <CheckCircle className="h-4 w-4" />
                  Approve Quote
                </button>
                <button onClick={handleReject} className="w-full btn-secondary">
                  <XCircle className="h-4 w-4" />
                  Reject Quote
                </button>
              </div>
            )}

            {status === 'approved' && (
              <div className="p-3 rounded-lg bg-success/10 text-center">
                <CheckCircle className="h-6 w-6 text-success mx-auto mb-1" />
                <p className="text-sm font-medium text-success">Quote Approved</p>
                <p className="text-xs text-success/80">
                  Our team will contact you shortly
                </p>
              </div>
            )}

            {status === 'rejected' && (
              <div className="p-3 rounded-lg bg-muted text-center">
                <XCircle className="h-6 w-6 text-muted-foreground mx-auto mb-1" />
                <p className="text-sm font-medium text-muted-foreground">
                  Quote Rejected
                </p>
              </div>
            )}
          </div>

          {/* Help */}
          <div className="card-industrial p-4">
            <h3 className="text-sm font-medium text-foreground mb-2">
              Questions?
            </h3>
            <p className="text-xs text-muted-foreground">
              Contact our team for any questions about this quote.
            </p>
            <a
              href="mailto:quotes@fracktal.in"
              className="text-xs text-primary hover:underline mt-2 block"
            >
              quotes@fracktal.in
            </a>
          </div>
        </div>
      </div>
    </div>
  );
}
