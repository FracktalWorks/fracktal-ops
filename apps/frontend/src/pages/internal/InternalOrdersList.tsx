import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Package, Filter, AlertCircle } from 'lucide-react';
import { getAuthHeaders } from '@/lib/api';
import { PageHeader } from '@/components/shared/PageHeader';
import { DataTable, type DataTableColumn } from '@/components/shared/DataTable';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { StatCard } from '@/components/dashboard/StatCard';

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

export default function InternalOrdersList() {
  const [orders, setOrders] = useState<Order[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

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

  const columns: DataTableColumn<Order>[] = [
    {
      key: 'order',
      header: 'Order',
      render: (order) => (
        <>
          <p className="font-mono text-sm font-medium text-foreground">{order.orderNumber}</p>
          <p className="text-xs text-muted-foreground capitalize">{order.deliveryMethod?.replace('_', ' ')}</p>
        </>
      ),
    },
    {
      key: 'customer',
      header: 'Customer',
      render: (order) => (
        <>
          <p className="text-sm font-medium text-foreground">{order.customer?.name || '—'}</p>
          <p className="text-xs text-muted-foreground">{order.customer?.company || order.customer?.email || ''}</p>
        </>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      render: (order) => <StatusBadge domain="order" status={order.status} />,
    },
    {
      key: 'process',
      header: 'Process',
      render: (order) =>
        order.items.length > 0
          ? Array.from(new Set(order.items.map((i: any) => i.processName || i.jobItem?.process?.name || 'FDM'))).join(', ')
          : 'FDM',
    },
    {
      key: 'material',
      header: 'Material',
      render: (order) =>
        order.items.length > 0
          ? Array.from(new Set(order.items.map((i: any) => i.materialName || i.jobItem?.material?.name || '—'))).join(', ')
          : '—',
    },
    {
      key: 'color',
      header: 'Color',
      render: (order) =>
        order.items.length > 0
          ? Array.from(new Set(order.items.map((i: any) => i.color || i.jobItem?.color || '—'))).join(', ')
          : '—',
    },
    {
      key: 'qty',
      header: 'Qty',
      render: (order) => order.items?.reduce((sum: number, i: any) => sum + (i.quantity || 1), 0) || 0,
    },
    {
      key: 'total',
      header: 'Total',
      align: 'right',
      render: (order) => <span className="font-mono font-semibold text-foreground">₹{(order.totalAmount || 0).toLocaleString()}</span>,
    },
    {
      key: 'placed',
      header: 'Placed',
      render: (order) => <span className="text-sm text-muted-foreground">{new Date(order.placedAt).toLocaleDateString()}</span>,
    },
    {
      key: 'delivery',
      header: 'Delivery',
      render: (order) => <span className="text-sm text-muted-foreground">~{order.estimatedDays} days</span>,
    },
    {
      key: 'actions',
      header: '',
      render: (order) => (
        <Link to={`/dashboard/orders/${order.id}`} className="text-primary hover:underline text-sm">
          View
        </Link>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Package}
        title="Orders"
        subtitle="Track and manage production orders"
        actions={
          <button className="btn-secondary">
            <Filter className="h-4 w-4" />
            Filter
          </button>
        }
      />

      <div className="grid gap-4 sm:grid-cols-4">
        <StatCard label="Total Orders" value={orders.length} icon={<Package className="h-5 w-5" />} />
        <StatCard label="Placed" value={orders.filter((o) => o.status === 'placed').length} icon={<Package className="h-5 w-5" />} />
        <StatCard label="In Production" value={orders.filter((o) => o.status === 'in_production').length} icon={<Package className="h-5 w-5" />} />
        <StatCard
          label="Completed"
          value={orders.filter((o) => ['shipped', 'delivered'].includes(o.status)).length}
          icon={<Package className="h-5 w-5" />}
        />
      </div>

      {!loading && error && (
        <div className="card-industrial p-6 flex items-center gap-3 text-destructive">
          <AlertCircle className="h-5 w-5 shrink-0" />
          <p className="text-sm">{error}</p>
        </div>
      )}

      {!error && (
        <DataTable
          columns={columns}
          data={orders}
          getRowKey={(o) => o.id}
          loading={loading}
          loadingMessage="Loading orders..."
          emptyMessage="No orders yet"
          searchPlaceholder="Search orders..."
          searchKeys={(o) => [o.orderNumber, o.customer?.name, o.customer?.company, o.status]}
        />
      )}
    </div>
  );
}
