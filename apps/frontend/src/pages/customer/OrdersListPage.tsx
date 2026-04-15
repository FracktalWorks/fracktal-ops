import { useNavigate } from 'react-router-dom';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { Package, Clock, CheckCircle, Truck, XCircle } from 'lucide-react';
import { cn } from '@/lib/utils';

const statusConfig = {
  placed: {
    label: 'Placed',
    icon: Clock,
    color: 'bg-slate-100 text-slate-800',
  },
  pending: {
    label: 'Pending',
    icon: Clock,
    color: 'bg-yellow-100 text-yellow-800',
  },
  confirmed: {
    label: 'Confirmed',
    icon: CheckCircle,
    color: 'bg-blue-100 text-blue-800',
  },
  in_production: {
    label: 'In Production',
    icon: Package,
    color: 'bg-purple-100 text-purple-800',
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
  cancelled: {
    label: 'Cancelled',
    icon: XCircle,
    color: 'bg-red-100 text-red-800',
  },
};

export default function OrdersListPage() {
  const navigate = useNavigate();
  const { orders } = useCustomerJobStore();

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
      <div className="mb-6">
        <h1 className="text-2xl font-bold text-white">My Orders</h1>
        <p className="text-sm text-gray-400 mt-1">
          Track your orders and view details
        </p>
      </div>

      <div className="space-y-4">
        {orders.map((order) => {
          const status = statusConfig[order.status] ?? {
            label: 'Unknown',
            icon: Clock,
            color: 'bg-slate-100 text-slate-800',
          };
          const StatusIcon = status.icon;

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
                  {order.items.length} {order.items.length === 1 ? 'item' : 'items'}
                </div>
                <div className="text-lg font-bold text-white">
                  ₹{order.total.toLocaleString('en-IN')}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
