import { useMemo, useState } from 'react';
import { Link, Navigate, useSearchParams } from 'react-router-dom';
import { Package, Filter, AlertCircle } from 'lucide-react';
import { useAwaitingCheckoutOrdersQuery, useNeedsQuoteOrdersQuery, useOrdersQuery } from '@/hooks/useInternalData';
import { PageHeader } from '@/components/shared/PageHeader';
import { DataTable, type DataTableColumn } from '@/components/shared/DataTable';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { StatCard } from '@/components/dashboard/StatCard';
import type { OrderItem } from '@/types/internal';
import { NEEDS_QUOTE } from '@/components/internal/ReviewStageBadge';
import { filterNeedsQuoteOrders } from '@/lib/quoteRows';
import { formatINR } from '@/lib/money';

interface Order {
  id: string;
  orderNumber: string;
  status: string;
  /** Submitted for review: needs_quote / quote_sent / quote_rejected (review_stage.py). */
  reviewStage?: string | null;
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
  billingName?: string | null;
  billingCompany?: string | null;
  contactEmail?: string | null;
  items: OrderItem[];
}

const STATUS_LABELS: Record<string, string> = {
  model_confirmed: 'Awaiting checkout',
  placed: 'Placed',
  quote_approved: 'Quote accepted',
  confirmed: 'Confirmed',
  in_production: 'In Production',
  quality_check: 'Quality Check',
  ready: 'Ready',
  shipped: 'Shipped',
  delivered: 'Delivered',
};

// Filter value for pre-checkout orders. The default orders query excludes
// 'model_confirmed' server-side, so this view reads its own query.
const AWAITING_CHECKOUT = 'awaiting_checkout';

export default function InternalOrdersList() {
  // Shares its cache with InternalDashboard (same query key) — see
  // useInternalData.ts.
  const { data, isLoading: ordersLoading, error: ordersError } = useOrdersQuery();
  const { data: needsQuoteOrdersData } = useNeedsQuoteOrdersQuery();
  const {
    data: awaitingData,
    isLoading: awaitingLoading,
    error: awaitingError,
  } = useAwaitingCheckoutOrdersQuery();
  const allOrders = useMemo(() => (data || []) as Order[], [data]);
  // A submitted order still in the quote loop (needs a quote, quote sent or
  // rejected) is a quote, listed in All Quotes, until the customer accepts
  // it. Listing it here too showed one request in both places (#433).
  const orders = useMemo(() => allOrders.filter((o) => !o.reviewStage), [allOrders]);
  const inQuoteLoop = useMemo(
    () => filterNeedsQuoteOrders(needsQuoteOrdersData ?? allOrders).length,
    [needsQuoteOrdersData, allOrders]
  );
  const awaitingOrders = useMemo(() => (awaitingData || []) as Order[], [awaitingData]);
  const [searchParams] = useSearchParams();
  const [statusFilter, setStatusFilter] = useState<string>(searchParams.get('filter') || 'all');
  const showingAwaiting = statusFilter === AWAITING_CHECKOUT;

  const loading = showingAwaiting ? awaitingLoading : ordersLoading;
  const queryError = showingAwaiting ? awaitingError : ordersError;
  const error = queryError ? (queryError as Error).message || 'Failed to load orders' : null;

  const statusesPresent = useMemo(
    () => Array.from(new Set(orders.map((o) => o.status))),
    [orders]
  );

  const filteredOrders = useMemo(() => {
    if (showingAwaiting) return awaitingOrders;
    return statusFilter === 'all' ? orders : orders.filter((o) => o.status === statusFilter);
  }, [orders, awaitingOrders, statusFilter, showingAwaiting]);

  // Old links to the "Needs quote" filter: those requests are in All Quotes now.
  if (searchParams.get('filter') === NEEDS_QUOTE) return <Navigate to={`/dashboard/quotes?filter=${NEEDS_QUOTE}`} replace />;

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
          <p className="text-sm font-medium text-foreground">{order.billingName || order.customer?.name || '—'}</p>
          <p className="text-xs text-muted-foreground">{order.billingCompany || order.customer?.company || order.contactEmail || order.customer?.email || ''}</p>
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
          ? Array.from(new Set(order.items.map((i) => i.processName || i.jobItem?.processName || 'FDM'))).join(', ')
          : 'FDM',
    },
    {
      key: 'material',
      header: 'Material',
      render: (order) =>
        order.items.length > 0
          ? Array.from(new Set(order.items.map((i) => i.materialName || i.jobItem?.material?.name || '—'))).join(', ')
          : '—',
    },
    {
      key: 'color',
      header: 'Color',
      render: (order) =>
        order.items.length > 0
          ? Array.from(new Set(order.items.map((i) => i.color || i.jobItem?.color || '—'))).join(', ')
          : '—',
    },
    {
      key: 'qty',
      header: 'Qty',
      render: (order) => order.items?.reduce((sum, i) => sum + (i.quantity || 1), 0) || 0,
    },
    {
      key: 'total',
      header: 'Total',
      align: 'right',
      render: (order) => <span className="font-mono font-semibold text-foreground">{formatINR((order.totalAmount || 0), false)}</span>,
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
          <div className="relative">
            <Filter className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="btn-secondary appearance-none pl-9 pr-3"
              aria-label="Filter orders by status"
            >
              <option value="all">All statuses</option>
              {statusesPresent.map((status) => (
                <option key={status} value={status}>
                  {STATUS_LABELS[status] || status}
                </option>
              ))}
              <option value={AWAITING_CHECKOUT}>
                Awaiting checkout ({awaitingOrders.length})
              </option>
            </select>
          </div>
        }
      />

      <div className="grid gap-4 sm:grid-cols-4">
        <StatCard label="Total Orders" value={orders.length} icon={<Package className="h-5 w-5" />} />
        <Link to={`/dashboard/quotes?filter=${NEEDS_QUOTE}`} data-testid="orders-in-quote-loop">
          <StatCard label="Need a quote" value={inQuoteLoop} icon={<Package className="h-5 w-5" />} />
        </Link>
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
          data={filteredOrders}
          getRowKey={(o) => o.id}
          loading={loading}
          loadingMessage="Loading orders..."
          emptyMessage={
            statusFilter === 'all'
              ? 'No orders yet'
              : showingAwaiting
                ? 'No orders awaiting checkout'
                : `No ${STATUS_LABELS[statusFilter] || statusFilter} orders`
          }
          searchPlaceholder="Search orders..."
          searchKeys={(o) => [
            o.orderNumber,
            o.billingName,
            o.customer?.name,
            o.billingCompany,
            o.customer?.company,
            o.contactEmail,
            o.customer?.email,
            o.status,
            ...(o.items || []).flatMap((item) => [
              item.materialName,
              item.jobItem?.material?.name,
              item.processName,
              item.jobItem?.processName,
              item.color,
              item.jobItem?.color,
            ]),
          ]}
        />
      )}
    </div>
  );
}
