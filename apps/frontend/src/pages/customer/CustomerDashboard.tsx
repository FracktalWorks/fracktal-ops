import { Link } from 'react-router-dom';
import { useCustomerJobStore } from '@/store/customerJobStore';
import {
  Upload,
  Package,
  ShoppingCart,
  FileText,
  ArrowRight,
  Clock,
  CheckCircle,
  TrendingUp,
} from 'lucide-react';

export default function CustomerDashboard() {
  const { currentJob, cart, orders, quotes } = useCustomerJobStore();

  const pendingQuotes = quotes.filter((q) => q.status === 'pending').length;
  const recentOrders = orders.slice(-3).reverse();

  return (
    <div className="space-y-6 max-w-6xl">
      {/* Header */}
      <div className="animate-fade-in">
        <h1 className="text-3xl font-bold text-foreground">Welcome Back</h1>
        <p className="text-muted-foreground mt-1">
          Get instant quotes for your 3D printing projects
        </p>
      </div>

      {/* Quick Actions */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Link
          to="/upload"
          className="card-industrial p-5 group hover:border-primary/50 hover:shadow-glow transition-all duration-300"
        >
          <div className="flex items-center gap-4">
            <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-primary/10 text-primary group-hover:bg-primary group-hover:text-primary-foreground transition-all duration-300">
              <Upload className="h-6 w-6" />
            </div>
            <div>
              <h3 className="font-semibold text-foreground">Upload Parts</h3>
              <p className="text-sm text-muted-foreground">Get instant quote</p>
            </div>
          </div>
        </Link>

        <Link
          to="/job"
          className="card-industrial p-5 group hover:border-primary/50 transition-all duration-300"
        >
          <div className="flex items-center gap-4">
            <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-secondary text-muted-foreground group-hover:bg-primary/10 group-hover:text-primary transition-all duration-300">
              <Package className="h-6 w-6" />
            </div>
            <div>
              <h3 className="font-semibold text-foreground">My Job</h3>
              <p className="text-sm text-muted-foreground">
                {currentJob?.items.length || 0} parts
              </p>
            </div>
          </div>
        </Link>

        <Link
          to="/checkout"
          className="card-industrial p-5 group hover:border-primary/50 transition-all duration-300"
        >
          <div className="flex items-center gap-4">
            <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-secondary text-muted-foreground group-hover:bg-primary/10 group-hover:text-primary transition-all duration-300 relative">
              <ShoppingCart className="h-6 w-6" />
              {cart.length > 0 && (
                <span className="absolute -top-1 -right-1 h-5 w-5 rounded-full bg-primary text-xs font-bold text-primary-foreground flex items-center justify-center">
                  {cart.length}
                </span>
              )}
            </div>
            <div>
              <h3 className="font-semibold text-foreground">Cart</h3>
              <p className="text-sm text-muted-foreground">
                {cart.length} items
              </p>
            </div>
          </div>
        </Link>

        <Link
          to="/quotes"
          className="card-industrial p-5 group hover:border-primary/50 transition-all duration-300"
        >
          <div className="flex items-center gap-4">
            <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-secondary text-muted-foreground group-hover:bg-primary/10 group-hover:text-primary transition-all duration-300 relative">
              <FileText className="h-6 w-6" />
              {pendingQuotes > 0 && (
                <span className="absolute -top-1 -right-1 h-5 w-5 rounded-full bg-amber-500 text-xs font-bold text-white flex items-center justify-center">
                  {pendingQuotes}
                </span>
              )}
            </div>
            <div>
              <h3 className="font-semibold text-foreground">Quotes</h3>
              <p className="text-sm text-muted-foreground">
                {pendingQuotes > 0 ? `${pendingQuotes} pending` : 'View all'}
              </p>
            </div>
          </div>
        </Link>
      </div>

      {/* Stats */}
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="card-industrial p-5">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
              <Package className="h-5 w-5" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground">{orders.length}</p>
              <p className="text-sm text-muted-foreground">Total Orders</p>
            </div>
          </div>
        </div>

        <div className="card-industrial p-5">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-amber-500/10 text-amber-500">
              <Clock className="h-5 w-5" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground">
                {orders.filter((o) => o.status === 'in_production').length}
              </p>
              <p className="text-sm text-muted-foreground">In Production</p>
            </div>
          </div>
        </div>

        <div className="card-industrial p-5">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-success/10 text-success">
              <CheckCircle className="h-5 w-5" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground">
                {orders.filter((o) => o.status === 'completed').length}
              </p>
              <p className="text-sm text-muted-foreground">Completed</p>
            </div>
          </div>
        </div>
      </div>

      {/* Recent Orders */}
      {recentOrders.length > 0 && (
        <div className="card-industrial overflow-hidden">
          <div className="p-4 border-b border-border flex items-center justify-between">
            <h2 className="font-semibold text-foreground">Recent Orders</h2>
            <Link
              to="/quotes"
              className="text-sm text-primary hover:underline flex items-center gap-1"
            >
              View All
              <ArrowRight className="h-3 w-3" />
            </Link>
          </div>
          <div className="divide-y divide-border">
            {recentOrders.map((order) => (
              <Link
                key={order.id}
                to={`/order/${order.id}`}
                className="flex items-center gap-4 p-4 hover:bg-muted/30 transition-colors"
              >
                <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-muted">
                  <Package className="h-5 w-5 text-muted-foreground" />
                </div>
                <div className="flex-1 min-w-0">
                  <p className="font-mono text-sm font-medium text-foreground">
                    {order.orderNumber}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {order.items.length} items • {new Date(order.placedAt).toLocaleDateString()}
                  </p>
                </div>
                <div className="text-right">
                  <p className="font-mono font-semibold text-foreground">
                    ₹{order.total.toLocaleString()}
                  </p>
                  <span className="text-xs capitalize text-muted-foreground">
                    {order.status.replace('_', ' ')}
                  </span>
                </div>
              </Link>
            ))}
          </div>
        </div>
      )}

      {/* Empty state */}
      {orders.length === 0 && (
        <div className="card-industrial p-8 text-center">
          <div className="mx-auto h-16 w-16 rounded-2xl bg-muted flex items-center justify-center mb-4">
            <Upload className="h-8 w-8 text-muted-foreground" />
          </div>
          <h3 className="text-lg font-semibold text-foreground">
            Ready to get started?
          </h3>
          <p className="text-muted-foreground mt-1 mb-4">
            Upload your 3D files to get instant quotes
          </p>
          <Link to="/upload" className="btn-primary inline-flex">
            <Upload className="h-4 w-4" />
            Upload Parts
            <ArrowRight className="h-4 w-4" />
          </Link>
        </div>
      )}
    </div>
  );
}
