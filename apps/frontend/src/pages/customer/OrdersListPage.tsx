import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Package, Clock, CheckCircle, Truck, XCircle, RefreshCw, AlertCircle, Loader2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useAuthStore } from '@/store/authStore';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

const statusConfig: Record<string, { label: string; icon: any; color: string }> = {
  placed: {
    label: 'Placed',
    icon: Clock,
    color: 'bg-slate-100 text-slate-800',
  },
  in_production: {
    label: 'In Production',
    icon: Package,
    color: 'bg-purple-100 text-purple-800',
  },
  quality_check: {
    label: 'Quality Check',
    icon: CheckCircle,
    color: 'bg-yellow-100 text-yellow-800',
  },
  ready: {
    label: 'Ready',
    icon: Package,
    color: 'bg-blue-100 text-blue-800',
  },
  shipped: {
    label: 'Shipped',
    icon: Truck,
    color: 'bg-indigo-100 text-indigo-800',
  },
  delivered: {
    label: 'Delivered',
    icon: CheckCircle,
    color: 'bg-green-100 text-green-800',
  },
};

interface OrderItem {
  id: string;
  fileName: string;
  quantity: number;
}

interface Order {
  id: string;
  orderNumber: string;
  status: string;
  totalAmount: number;
  placedAt: string;
  items: OrderItem[];
  projectName?: string;
}

export default function OrdersListPage() {
  const navigate = useNavigate();
  const { user } = useAuthStore();
  const [orders, setOrders] = useState<Order[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchOrders = async () => {
    try {
      setLoading(true);
      setError(null);
      // We want to fetch all orders EXCEPT 'confirmed' (which are basically draft quotes)
      // Since the backend doesn't support 'not_status' filtering easily, we'll fetch all and filter in JS.
      // Alternatively, we could fetch by the user ID.
      // For now, let's fetch all and filter out 'confirmed'.
      
      const res = await fetch(`${BACKEND}/api/customers/orders/all?limit=200`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      
      // Filter out 'confirmed' and 'draft' orders, and only show orders belonging to the current user if authenticated
      const validOrders = (data.orders || []).filter((o: any) => {
        if (o.status === 'confirmed' || o.status === 'draft') return false;
        // If user is logged in, only show their orders. If not, show all (for testing/demo)
        // Ideally the backend should filter this based on auth token.
        if (user && o.userId && o.userId !== user.id) return false;
        return true;
      });
      
      setOrders(validOrders);
    } catch (err: any) {
      setError(err.message || 'Failed to load orders');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchOrders();
  }, [user]);

  if (loading) {
    return (
      <div className="max-w-4xl mx-auto flex flex-col items-center justify-center py-24 text-muted-foreground">
        <Loader2 className="h-8 w-8 animate-spin mb-4" />
        <p>Loading your orders...</p>
      </div>
    );
  }

  if (error) {
    return (
      <div className="max-w-4xl mx-auto">
        <div className="card-industrial p-6 flex flex-col items-center text-center text-destructive">
          <AlertCircle className="h-10 w-10 mb-2 shrink-0" />
          <p className="font-medium text-lg">Failed to load orders</p>
          <p className="text-sm mt-1 text-destructive/70">{error}</p>
          <button onClick={fetchOrders} className="btn-secondary mt-4">
            Retry
          </button>
        </div>
      </div>
    );
  }

  if (orders.length === 0) {
    return (
      <div className="max-w-2xl mx-auto text-center py-16">
        <div className="w-20 h-20 mx-auto bg-[#1a1a1a] rounded-full flex items-center justify-center mb-4">
          <Package className="h-10 w-10 text-gray-600" />
        </div>
        <h1 className="text-2xl font-bold text-white mb-2">No orders yet</h1>
        <p className="text-gray-400 mb-6">
          Your orders will appear here once you place them
        </p>
        <button
          onClick={() => navigate('/')}
          className="px-6 py-2.5 bg-primary text-primary-foreground rounded-lg font-medium hover:opacity-90 transition-all"
        >
          Get a Quote
        </button>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold text-white">My Orders</h1>
          <p className="text-sm text-gray-400 mt-1">
            Track your orders and view details
          </p>
        </div>
        <button
          onClick={fetchOrders}
          disabled={loading}
          className="btn-secondary text-sm"
        >
          <RefreshCw className={cn('h-4 w-4', loading && 'animate-spin')} />
          Refresh
        </button>
      </div>

      <div className="space-y-4">
        {orders.map((order) => {
          const status = statusConfig[order.status] ?? {
            label: order.status.replace('_', ' ').replace(/\b\w/g, l => l.toUpperCase()),
            icon: Clock,
            color: 'bg-slate-100 text-slate-800',
          };
          const StatusIcon = status.icon;
          const itemCount = order.items?.length || 0;

          return (
            <div
              key={order.id}
              onClick={() => navigate(`/order/${order.id}`)}
              className="bg-[#1a1a1a] rounded-lg border border-[#333] p-4 hover:shadow-md transition-shadow cursor-pointer"
            >
              <div className="flex items-start justify-between mb-3">
                <div>
                  <p className="font-mono text-sm font-semibold text-white">
                    {order.orderNumber}
                  </p>
                  {order.projectName && (
                    <p className="text-xs font-semibold text-[#ff5b43] mt-1">
                      {order.projectName}
                    </p>
                  )}
                  <p className="text-xs text-gray-400 mt-1">
                    Placed on {new Date(order.placedAt).toLocaleDateString('en-IN', {
                      day: 'numeric',
                      month: 'short',
                      year: 'numeric',
                    })}
                  </p>
                </div>
                <span
                  className={cn(
                    'px-3 py-1 rounded-full text-xs font-medium flex items-center gap-1.5',
                    status.color
                  )}
                >
                  <StatusIcon className="h-3.5 w-3.5" />
                  {status.label}
                </span>
              </div>

              <div className="flex items-center justify-between pt-3 border-t border-[#333]">
                <div className="text-sm text-gray-400">
                  {itemCount} {itemCount === 1 ? 'item' : 'items'}
                </div>
                <div className="text-lg font-bold text-white">
                  ₹{(order.totalAmount || 0).toLocaleString('en-IN')}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
