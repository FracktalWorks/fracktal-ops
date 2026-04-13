import { Link } from 'react-router-dom';
import { useInternalQuoteStore } from '@/store/internalQuoteStore';
import { 
  LayoutDashboard, 
  FileText, 
  Clock, 
  CheckCircle, 
  Package,
  Plus,
  ArrowRight,
  TrendingUp,
  DollarSign,
} from 'lucide-react';
import { cn } from '@/lib/utils';

// Mock data for internal dashboard
const mockPendingQuotes = [
  { id: '1', number: 'Q-ABC123', customer: 'ACME Corp', items: 5, total: 12500, createdAt: '2 hours ago', status: 'pending_review' },
  { id: '2', number: 'Q-DEF456', customer: 'TechStart Inc', items: 3, total: 8200, createdAt: '5 hours ago', status: 'draft' },
  { id: '3', number: 'Q-GHI789', customer: 'MegaCorp', items: 12, total: 45000, createdAt: '1 day ago', status: 'sent' },
];

const mockRecentOrders = [
  { id: '1', number: 'FW-XYZ123', customer: 'BuildRight', items: 8, total: 28000, status: 'in_production' },
  { id: '2', number: 'FW-ABC456', customer: 'ProtoLabs', items: 2, total: 5600, status: 'shipped' },
];

const statusColors = {
  draft: 'bg-muted text-muted-foreground',
  pending_review: 'bg-amber-500/10 text-amber-500',
  approved: 'bg-blue-500/10 text-blue-500',
  sent: 'bg-purple-500/10 text-purple-500',
  accepted: 'bg-success/10 text-success',
  rejected: 'bg-destructive/10 text-destructive',
  in_production: 'bg-blue-500/10 text-blue-500',
  shipped: 'bg-purple-500/10 text-purple-500',
  delivered: 'bg-success/10 text-success',
};

export default function InternalDashboard() {
  const { internalQuotes, internalOrders } = useInternalQuoteStore();

  return (
    <>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div className="animate-fade-in">
            <div className="flex items-center gap-3 mb-1">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl gradient-primary shadow-glow">
                <LayoutDashboard className="h-5 w-5 text-primary-foreground" />
              </div>
              <h1 className="text-3xl font-bold text-foreground">Internal Dashboard</h1>
            </div>
            <p className="text-muted-foreground ml-[52px]">
              Sales & BD workflow management
            </p>
          </div>
          <Link to="/internal/quote/new" className="btn-primary group">
            <Plus className="h-4 w-4" />
            New Quote
            <ArrowRight className="h-4 w-4 opacity-0 -ml-2 group-hover:opacity-100 group-hover:ml-0 transition-all" />
          </Link>
        </div>

        {/* Stats */}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="card-industrial p-5 animate-fade-in">
            <div className="flex items-start justify-between">
              <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-amber-500/10 text-amber-500">
                <Clock className="h-5 w-5" />
              </div>
              <span className="text-xs font-medium text-amber-500 bg-amber-500/10 px-2 py-1 rounded-full">
                +3 today
              </span>
            </div>
            <div className="mt-4">
              <p className="text-3xl font-bold text-foreground">12</p>
              <p className="text-sm text-muted-foreground mt-1">Pending Quotes</p>
            </div>
          </div>

          <div className="card-industrial p-5 animate-fade-in" style={{ animationDelay: '50ms' }}>
            <div className="flex items-start justify-between">
              <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-success/10 text-success">
                <CheckCircle className="h-5 w-5" />
              </div>
            </div>
            <div className="mt-4">
              <p className="text-3xl font-bold text-foreground">8</p>
              <p className="text-sm text-muted-foreground mt-1">Approved This Week</p>
            </div>
          </div>

          <div className="card-industrial p-5 animate-fade-in" style={{ animationDelay: '100ms' }}>
            <div className="flex items-start justify-between">
              <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-primary/10 text-primary">
                <DollarSign className="h-5 w-5" />
              </div>
              <span className="text-xs font-medium text-success bg-success/10 px-2 py-1 rounded-full flex items-center gap-1">
                <TrendingUp className="h-3 w-3" />
                12%
              </span>
            </div>
            <div className="mt-4">
              <p className="text-3xl font-bold text-foreground">₹4.2L</p>
              <p className="text-sm text-muted-foreground mt-1">Pipeline Value</p>
            </div>
          </div>

          <div className="card-industrial p-5 animate-fade-in" style={{ animationDelay: '150ms' }}>
            <div className="flex items-start justify-between">
              <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-blue-500/10 text-blue-500">
                <Package className="h-5 w-5" />
              </div>
            </div>
            <div className="mt-4">
              <p className="text-3xl font-bold text-foreground">5</p>
              <p className="text-sm text-muted-foreground mt-1">Active Orders</p>
            </div>
          </div>
        </div>

        <div className="grid gap-6 lg:grid-cols-2">
          {/* Pending Quotes */}
          <div className="card-industrial overflow-hidden animate-fade-in" style={{ animationDelay: '200ms' }}>
            <div className="p-4 border-b border-border flex items-center justify-between">
              <h2 className="font-semibold text-foreground">Pending Quotes</h2>
              <Link to="/internal/quotes" className="text-sm text-primary hover:underline flex items-center gap-1">
                View All
                <ArrowRight className="h-3 w-3" />
              </Link>
            </div>
            <div className="divide-y divide-border">
              {mockPendingQuotes.map((quote) => (
                <Link
                  key={quote.id}
                  to={`/internal/quote/${quote.id}`}
                  className="flex items-center gap-4 p-4 hover:bg-muted/30 transition-colors"
                >
                  <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-muted">
                    <FileText className="h-5 w-5 text-muted-foreground" />
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2">
                      <p className="font-mono text-sm font-medium text-foreground">{quote.number}</p>
                      <span className={cn(
                        'px-2 py-0.5 rounded-full text-[10px] font-medium capitalize',
                        statusColors[quote.status as keyof typeof statusColors]
                      )}>
                        {quote.status.replace('_', ' ')}
                      </span>
                    </div>
                    <p className="text-xs text-muted-foreground mt-0.5">
                      {quote.customer} • {quote.items} items • {quote.createdAt}
                    </p>
                  </div>
                  <p className="font-mono font-semibold text-foreground">₹{quote.total.toLocaleString()}</p>
                </Link>
              ))}
            </div>
          </div>

          {/* Active Orders */}
          <div className="card-industrial overflow-hidden animate-fade-in" style={{ animationDelay: '250ms' }}>
            <div className="p-4 border-b border-border flex items-center justify-between">
              <h2 className="font-semibold text-foreground">Active Orders</h2>
              <Link to="/internal/orders" className="text-sm text-primary hover:underline flex items-center gap-1">
                View All
                <ArrowRight className="h-3 w-3" />
              </Link>
            </div>
            <div className="divide-y divide-border">
              {mockRecentOrders.map((order) => (
                <Link
                  key={order.id}
                  to={`/internal/order/${order.id}`}
                  className="flex items-center gap-4 p-4 hover:bg-muted/30 transition-colors"
                >
                  <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-muted">
                    <Package className="h-5 w-5 text-muted-foreground" />
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2">
                      <p className="font-mono text-sm font-medium text-foreground">{order.number}</p>
                      <span className={cn(
                        'px-2 py-0.5 rounded-full text-[10px] font-medium capitalize',
                        statusColors[order.status as keyof typeof statusColors]
                      )}>
                        {order.status.replace('_', ' ')}
                      </span>
                    </div>
                    <p className="text-xs text-muted-foreground mt-0.5">
                      {order.customer} • {order.items} items
                    </p>
                  </div>
                  <p className="font-mono font-semibold text-foreground">₹{order.total.toLocaleString()}</p>
                </Link>
              ))}

              {mockRecentOrders.length === 0 && (
                <div className="p-8 text-center">
                  <p className="text-sm text-muted-foreground">No active orders</p>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Quick Actions */}
        <div className="grid gap-4 sm:grid-cols-3 animate-fade-in" style={{ animationDelay: '300ms' }}>
          <Link
            to="/internal/quote/new"
            className="card-industrial p-6 group hover:border-primary/50 hover:shadow-glow transition-all duration-300"
          >
            <div className="flex items-center gap-4">
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-primary/10 text-primary group-hover:bg-primary group-hover:text-primary-foreground transition-all duration-300">
                <Plus className="h-6 w-6" />
              </div>
              <div>
                <h3 className="font-semibold text-foreground">New Quote</h3>
                <p className="text-sm text-muted-foreground">Create internal quote</p>
              </div>
            </div>
          </Link>

          <Link
            to="/upload"
            className="card-industrial p-6 group hover:border-primary/50 hover:shadow-glow transition-all duration-300"
          >
            <div className="flex items-center gap-4">
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-secondary text-muted-foreground group-hover:bg-primary/10 group-hover:text-primary transition-all duration-300">
                <FileText className="h-6 w-6" />
              </div>
              <div>
                <h3 className="font-semibold text-foreground">Quick Quote</h3>
                <p className="text-sm text-muted-foreground">Customer-facing flow</p>
              </div>
            </div>
          </Link>

          <Link
            to="/admin/pricing"
            className="card-industrial p-6 group hover:border-primary/50 hover:shadow-glow transition-all duration-300"
          >
            <div className="flex items-center gap-4">
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-secondary text-muted-foreground group-hover:bg-primary/10 group-hover:text-primary transition-all duration-300">
                <DollarSign className="h-6 w-6" />
              </div>
              <div>
                <h3 className="font-semibold text-foreground">Pricing Engine</h3>
                <p className="text-sm text-muted-foreground">Configure equations</p>
              </div>
            </div>
          </Link>
        </div>
      </div>
    </>
  );
}
