import { Link } from 'react-router-dom';
import { useInternalQuoteStore } from '@/store/internalQuoteStore';
import {
  Package,
  Clock,
  CheckCircle,
  Truck,
  Factory,
  Search,
  Filter,
} from 'lucide-react';
import { cn } from '@/lib/utils';

// Mock orders for demo
const mockOrders = [
  {
    id: '1',
    orderNumber: 'FW-XYZ123',
    quoteId: '1',
    customer: { name: 'John Smith', company: 'ACME Corp', email: 'john@acme.com' },
    items: [],
    status: 'in_production' as const,
    total: 14012,
    placedAt: new Date(Date.now() - 3 * 24 * 60 * 60 * 1000),
    dueDate: new Date(Date.now() + 7 * 24 * 60 * 60 * 1000),
    assignedTo: 'Production Team A',
  },
  {
    id: '2',
    orderNumber: 'FW-ABC456',
    quoteId: '2',
    customer: { name: 'Jane Doe', company: 'TechStart', email: 'jane@techstart.com' },
    items: [],
    status: 'quality_check' as const,
    total: 9676,
    placedAt: new Date(Date.now() - 5 * 24 * 60 * 60 * 1000),
    dueDate: new Date(Date.now() + 2 * 24 * 60 * 60 * 1000),
    assignedTo: 'QC Team',
  },
  {
    id: '3',
    orderNumber: 'FW-DEF789',
    customer: { name: 'Bob Wilson', company: 'MegaCorp', email: 'bob@megacorp.com' },
    items: [],
    status: 'shipped' as const,
    total: 47790,
    placedAt: new Date(Date.now() - 10 * 24 * 60 * 60 * 1000),
  },
  {
    id: '4',
    orderNumber: 'FW-GHI012',
    customer: { name: 'Alice Brown', company: 'StartupXYZ', email: 'alice@startup.com' },
    items: [],
    status: 'pending' as const,
    total: 5500,
    placedAt: new Date(Date.now() - 1 * 24 * 60 * 60 * 1000),
  },
];

const statusConfig = {
  pending: { label: 'Pending', color: 'bg-amber-500/10 text-amber-500', icon: Clock },
  in_production: { label: 'In Production', color: 'bg-blue-500/10 text-blue-500', icon: Factory },
  quality_check: { label: 'Quality Check', color: 'bg-purple-500/10 text-purple-500', icon: CheckCircle },
  ready: { label: 'Ready', color: 'bg-success/10 text-success', icon: Package },
  shipped: { label: 'Shipped', color: 'bg-indigo-500/10 text-indigo-500', icon: Truck },
  delivered: { label: 'Delivered', color: 'bg-success/10 text-success', icon: CheckCircle },
};

export default function InternalOrdersList() {
  const { internalOrders } = useInternalQuoteStore();

  // Combine store orders with mock orders
  const allOrders = [...internalOrders, ...mockOrders];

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
          <p className="text-muted-foreground ml-[52px]">
            Track and manage production orders
          </p>
        </div>
      </div>

      {/* Filters */}
      <div className="flex gap-4">
        <div className="flex-1 relative">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search orders..."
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
          <p className="text-2xl font-bold text-foreground">{allOrders.length}</p>
          <p className="text-sm text-muted-foreground">Total Orders</p>
        </div>
        <div className="card-industrial p-4">
          <p className="text-2xl font-bold text-amber-500">
            {allOrders.filter((o) => o.status === 'pending').length}
          </p>
          <p className="text-sm text-muted-foreground">Pending</p>
        </div>
        <div className="card-industrial p-4">
          <p className="text-2xl font-bold text-blue-500">
            {allOrders.filter((o) => o.status === 'in_production').length}
          </p>
          <p className="text-sm text-muted-foreground">In Production</p>
        </div>
        <div className="card-industrial p-4">
          <p className="text-2xl font-bold text-success">
            {allOrders.filter((o) => o.status === 'shipped' || o.status === 'delivered').length}
          </p>
          <p className="text-sm text-muted-foreground">Completed</p>
        </div>
      </div>

      {/* Orders Table */}
      <div className="card-industrial overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                  Order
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
                <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                  Placed
                </th>
                <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                  Due Date
                </th>
                <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                  Assigned To
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {allOrders.map((order, index) => {
                const status = statusConfig[order.status];
                const StatusIcon = status.icon;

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
                      {order.quoteId && (
                        <Link
                          to={`/internal/quote/${order.quoteId}`}
                          className="text-xs text-primary hover:underline"
                        >
                          View Quote
                        </Link>
                      )}
                    </td>
                    <td className="p-4">
                      <div>
                        <p className="text-sm font-medium text-foreground">
                          {order.customer.name}
                        </p>
                        <p className="text-xs text-muted-foreground">
                          {order.customer.company}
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
                        ₹{order.total.toLocaleString()}
                      </p>
                    </td>
                    <td className="p-4">
                      <p className="text-sm text-muted-foreground">
                        {new Date(order.placedAt).toLocaleDateString()}
                      </p>
                    </td>
                    <td className="p-4">
                      {order.dueDate ? (
                        <p className="text-sm text-foreground">
                          {new Date(order.dueDate).toLocaleDateString()}
                        </p>
                      ) : (
                        <span className="text-sm text-muted-foreground">-</span>
                      )}
                    </td>
                    <td className="p-4">
                      {order.assignedTo ? (
                        <p className="text-sm text-foreground">{order.assignedTo}</p>
                      ) : (
                        <span className="text-sm text-muted-foreground">Unassigned</span>
                      )}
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
