import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Package, Clock, CheckCircle, Truck, Factory,
  Search, Filter, Loader2, AlertCircle,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { getAuthHeaders } from '@/lib/api';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

interface Order {
  id: string;
  orderNumber: string;
  status: string;
  subtotal: number;
  taxAmount: number;
  totalAmount: number;
  deliveryMethod: string;
  paymentMethod: string;
  placedAt: string;
  updatedAt: string;
  estimatedDays: number;
  customer: {
    id: string;
    name: string;
    email: string;
    company?: string;
    phone?: string;
  } | null;
  items: any[];
}

const statusConfig: Record<string, { label: string; color: string; icon: any }> = {
  placed:         { label: 'Placed',        color: 'bg-success/10 text-success',          icon: CheckCircle },
  confirmed:      { label: 'Confirmed',     color: 'bg-blue-500/10 text-blue-500',        icon: CheckCircle },
  in_production:  { label: 'In Production', color: 'bg-cyan-500/10 text-cyan-500',        icon: Factory },
  quality_check:  { label: 'Quality Check', color: 'bg-purple-500/10 text-purple-500',    icon: CheckCircle },
  ready:          { label: 'Ready',         color: 'bg-success/10 text-success',          icon: Package },
  shipped:        { label: 'Shipped',       color: 'bg-indigo-500/10 text-indigo-500',    icon: Truck },
  delivered:      { label: 'Delivered',     color: 'bg-success/10 text-success',          icon: CheckCircle },
};

export default function InternalOrdersList() {
  const [orders, setOrders]   = useState<Order[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState<string | null>(null);
  const [search, setSearch]   = useState('');

  useEffect(() => {
    const fetchOrders = async () => {
      try {
        setLoading(true);
        const res = await fetch(`${BACKEND}/api/customers/orders/all?limit=200`, {
          headers: getAuthHeaders(),
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        setOrders(data.orders || []);
      } catch (err: any) {
        setError(err.message || 'Failed to load orders');
      } finally {
        setLoading(false);
      }
    };
    fetchOrders();
  }, []);

  const filtered = orders.filter((o) => {
    if (!search) return true;
    const s = search.toLowerCase();
    return (
      o.orderNumber.toLowerCase().includes(s) ||
      o.customer?.name?.toLowerCase().includes(s) ||
      o.customer?.company?.toLowerCase().includes(s) ||
      o.status.toLowerCase().includes(s)
    );
  });

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="animate-fade-in">
          <div className="flex items-center gap-3 mb-1">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <Package className="h-5 w-5 text-primary" />
            </div>
            <h1 className="text-3xl font-bold text-foreground">Orders</h1>
          </div>
          <p className="text-muted-foreground ml-[52px]">Track and manage production orders</p>
        </div>
      </div>

      {/* Filters */}
      <div className="flex gap-4">
        <div className="flex-1 relative">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search orders..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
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
          <p className="text-2xl font-bold text-foreground">{orders.length}</p>
          <p className="text-sm text-muted-foreground">Total Orders</p>
        </div>
        <div className="card-industrial p-4">
          <p className="text-2xl font-bold text-amber-500">
            {orders.filter((o) => o.status === 'placed').length}
          </p>
          <p className="text-sm text-muted-foreground">Placed</p>
        </div>
        <div className="card-industrial p-4">
          <p className="text-2xl font-bold text-cyan-500">
            {orders.filter((o) => o.status === 'in_production').length}
          </p>
          <p className="text-sm text-muted-foreground">In Production</p>
        </div>
        <div className="card-industrial p-4">
          <p className="text-2xl font-bold text-success">
            {orders.filter((o) => ['shipped', 'delivered'].includes(o.status)).length}
          </p>
          <p className="text-sm text-muted-foreground">Completed</p>
        </div>
      </div>

      {/* Loading / Error */}
      {loading && (
        <div className="card-industrial p-12 flex items-center justify-center gap-3 text-muted-foreground">
          <Loader2 className="h-5 w-5 animate-spin" />
          Loading orders...
        </div>
      )}

      {!loading && error && (
        <div className="card-industrial p-6 flex items-center gap-3 text-destructive">
          <AlertCircle className="h-5 w-5 shrink-0" />
          <p className="text-sm">{error}</p>
        </div>
      )}

      {/* Orders Table */}
      {!loading && !error && (
        <div className="card-industrial overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Order</th>
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Customer</th>
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Status</th>
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Process</th>
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Material</th>
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Color</th>
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Qty</th>
                  <th className="text-right p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Total</th>
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Placed</th>
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Delivery</th>
                  <th className="p-4"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {filtered.length === 0 ? (
                  <tr>
                    <td colSpan={11} className="p-8 text-center text-muted-foreground text-sm">
                      {search ? 'No orders match your search' : 'No orders yet'}
                    </td>
                  </tr>
                ) : (
                  filtered.map((order, index) => {
                    const sc = statusConfig[order.status] || statusConfig.placed;
                    const StatusIcon = sc.icon;
                    return (
                      <tr
                        key={order.id}
                        className="hover:bg-muted/30 transition-colors animate-fade-in"
                        style={{ animationDelay: `${index * 30}ms` }}
                      >
                        <td className="p-4">
                          <p className="font-mono text-sm font-medium text-foreground">
                            {order.orderNumber}
                          </p>
                          <p className="text-xs text-muted-foreground capitalize">
                            {order.deliveryMethod?.replace('_', ' ')}
                          </p>
                        </td>
                        <td className="p-4">
                          <div>
                            <p className="text-sm font-medium text-foreground">
                              {order.customer?.name || '—'}
                            </p>
                            <p className="text-xs text-muted-foreground">
                              {order.customer?.company || order.customer?.email || ''}
                            </p>
                          </div>
                        </td>
                        <td className="p-4">
                          <span className={cn(
                            'inline-flex items-center gap-1 px-2 py-1 rounded-full text-xs font-medium',
                            sc.color
                          )}>
                            <StatusIcon className="h-3 w-3" />
                            {sc.label}
                          </span>
                        </td>
                        <td className="p-4">
                          <p className="text-sm text-foreground">
                            {order.items && order.items.length > 0
                              ? Array.from(new Set(order.items.map((i: any) => i.processName || i.jobItem?.process?.name || 'FDM'))).join(', ')
                              : 'FDM'}
                          </p>
                        </td>
                        <td className="p-4">
                          <p className="text-sm text-foreground">
                            {order.items && order.items.length > 0
                              ? Array.from(new Set(order.items.map((i: any) => i.materialName || i.jobItem?.material?.name || '—'))).join(', ')
                              : '—'}
                          </p>
                        </td>
                        <td className="p-4">
                          <p className="text-sm text-foreground">
                            {order.items && order.items.length > 0
                              ? Array.from(new Set(order.items.map((i: any) => i.color || i.jobItem?.color || '—'))).join(', ')
                              : '—'}
                          </p>
                        </td>
                        <td className="p-4">
                          <p className="text-sm text-foreground">
                            {order.items?.reduce((sum: number, i: any) => sum + (i.quantity || 1), 0) || 0}
                          </p>
                        </td>
                        <td className="p-4 text-right">
                          <p className="font-mono font-semibold text-foreground">
                            ₹{(order.totalAmount || 0).toLocaleString()}
                          </p>
                        </td>
                        <td className="p-4">
                          <p className="text-sm text-muted-foreground">
                            {new Date(order.placedAt).toLocaleDateString()}
                          </p>
                        </td>
                        <td className="p-4">
                          <p className="text-sm text-muted-foreground">
                            ~{order.estimatedDays} days
                          </p>
                        </td>
                        <td className="p-4">
                          <Link
                            to={`/internal/orders/${order.id}`}
                            className="text-primary hover:underline text-sm"
                          >
                            View
                          </Link>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
