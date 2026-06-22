import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  FileText, Clock, CheckCircle, Send, Calendar,
  ArrowRight, Loader2, AlertCircle, Package, RefreshCw, Info,
} from 'lucide-react';
import { cn } from '@/lib/utils';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

interface OrderItem {
  id: string;
  fileName: string;
  quantity: number;
  unitPrice: number;
  totalPrice: number;
  materialName?: string;
  color?: string;
  processName?: string;
}

interface ConfirmedOrder {
  id: string;
  orderNumber: string;
  status: string;
  subtotal: number;
  taxAmount: number;
  totalAmount: number;
  placedAt: string;
  items: OrderItem[];
}

export default function CustomerQuotesPage() {
  const [orders, setOrders]   = useState<ConfirmedOrder[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState<string | null>(null);
  const navigate = useNavigate();

  const fetchConfirmedOrders = async () => {
    try {
      setLoading(true);
      setError(null);
      const res = await fetch(`${BACKEND}/api/customers/orders/all?status_filter=confirmed&limit=200`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setOrders(data.orders || []);
    } catch (err: any) {
      setError(err.message || 'Failed to load confirmed orders');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { fetchConfirmedOrders(); }, []);

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      {/* Header */}
      <div className="animate-fade-in">
        <div className="flex items-center justify-between mb-1">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <FileText className="h-5 w-5 text-primary" />
            </div>
            <h1 className="text-3xl font-bold text-foreground">My Quotes</h1>
          </div>
          <button
            onClick={fetchConfirmedOrders}
            disabled={loading}
            className="btn-secondary text-sm"
          >
            <RefreshCw className={cn('h-4 w-4', loading && 'animate-spin')} />
            Refresh
          </button>
        </div>
        <p className="text-muted-foreground ml-[52px]">
          Your confirmed orders with approximate pricing
        </p>
      </div>

      {/* Disclaimer Banner */}
      <div className="flex items-start gap-3 rounded-xl border border-amber-500/30 bg-amber-500/5 p-4">
        <Info className="h-5 w-5 text-amber-500 shrink-0 mt-0.5" />
        <div>
          <p className="text-sm font-medium text-amber-500">Approximate Pricing</p>
          <p className="text-xs text-amber-500/80 mt-0.5">
            This is an approximate value and the final quotation may vary. Our team will review and provide a final quote.
          </p>
        </div>
      </div>

      {/* Stats */}
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="card-industrial p-4">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-lg bg-primary/10 flex items-center justify-center">
              <Package className="h-5 w-5 text-primary" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground">{orders.length}</p>
              <p className="text-sm text-muted-foreground">Confirmed Orders</p>
            </div>
          </div>
        </div>
        <div className="card-industrial p-4">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-lg bg-blue-500/10 flex items-center justify-center">
              <FileText className="h-5 w-5 text-blue-500" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground">
                {orders.reduce((sum, o) => sum + (o.items?.length || 0), 0)}
              </p>
              <p className="text-sm text-muted-foreground">Total Parts</p>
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
                ₹{orders.reduce((sum, o) => sum + (o.totalAmount || 0), 0).toLocaleString()}
              </p>
              <p className="text-sm text-muted-foreground">Total Value (approx)</p>
            </div>
          </div>
        </div>
      </div>

      {/* Loading */}
      {loading && (
        <div className="card-industrial p-12 flex items-center justify-center gap-3 text-muted-foreground">
          <Loader2 className="h-5 w-5 animate-spin" />
          Loading your confirmed orders…
        </div>
      )}

      {/* Error */}
      {!loading && error && (
        <div className="card-industrial p-6 flex items-center gap-3 text-destructive">
          <AlertCircle className="h-5 w-5 shrink-0" />
          <div>
            <p className="text-sm font-medium">Failed to load orders</p>
            <p className="text-xs mt-0.5 text-destructive/70">{error}</p>
          </div>
          <button onClick={fetchConfirmedOrders} className="ml-auto btn-secondary text-xs">
            Retry
          </button>
        </div>
      )}

      {/* Orders List */}
      {!loading && !error && (
        <>
          {orders.length === 0 ? (
            <div className="card-industrial p-12 text-center">
              <div className="mx-auto h-16 w-16 rounded-2xl bg-muted flex items-center justify-center mb-4">
                <FileText className="h-8 w-8 text-muted-foreground" />
              </div>
              <h3 className="text-lg font-semibold text-foreground">No confirmed orders yet</h3>
              <p className="text-muted-foreground mt-1 text-sm">
                Configure a part and click "Confirm Order" to see it here.
              </p>
              <Link to="/" className="btn-primary mt-4 inline-flex">
                <Package className="h-4 w-4" />
                Upload Parts
              </Link>
            </div>
          ) : (
            <div className="space-y-3">
              {orders.map((order, index) => {
                const itemCount = order.items?.length || 0;

                return (
                  <div
                    key={order.id}
                    className="card-industrial overflow-hidden animate-fade-in"
                    style={{ animationDelay: `${index * 50}ms` }}
                  >
                    <div className="p-5">
                      <div className="flex items-start gap-4">
                        {/* Icon */}
                        <div className="h-12 w-12 rounded-xl bg-primary/10 flex items-center justify-center shrink-0">
                          <Package className="h-5 w-5 text-primary" />
                        </div>

                        {/* Main info */}
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-3 flex-wrap">
                            <p className="font-mono text-base font-semibold text-foreground">
                              {order.orderNumber}
                            </p>
                            <span className="px-2.5 py-0.5 rounded-full text-xs font-medium flex items-center gap-1 bg-amber-500/10 text-amber-500">
                              <Clock className="h-3 w-3" />
                              Confirmed
                            </span>
                          </div>

                          <div className="mt-1 flex items-center gap-4 text-xs text-muted-foreground flex-wrap">
                            <span>{itemCount} part{itemCount !== 1 ? 's' : ''}</span>
                            <span>Confirmed {new Date(order.placedAt).toLocaleDateString()}</span>
                          </div>

                          {/* Items preview */}
                          {itemCount > 0 && (
                            <div className="mt-3 flex flex-wrap gap-2">
                              {order.items.slice(0, 3).map((item) => (
                                <span
                                  key={item.id}
                                  className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-muted text-xs text-muted-foreground"
                                >
                                  <Package className="h-3 w-3" />
                                  {item.fileName || 'Part'} × {item.quantity}
                                  {item.materialName && ` · ${item.materialName}`}
                                </span>
                              ))}
                              {itemCount > 3 && (
                                <span className="inline-flex items-center px-2 py-1 rounded-md bg-muted text-xs text-muted-foreground">
                                  +{itemCount - 3} more
                                </span>
                              )}
                            </div>
                          )}
                        </div>

                        {/* Price + CTA */}
                        <div className="text-right shrink-0">
                          <p className="font-mono text-xl font-bold text-foreground">
                            ₹{(order.totalAmount || 0).toLocaleString()}
                          </p>
                          <p className="text-xs text-muted-foreground">incl. GST (approx)</p>

                          <button
                            onClick={() => navigate(`/checkout?orderId=${order.id}`)}
                            className="btn-primary mt-3 text-sm inline-flex"
                          >
                            Proceed to Checkout
                            <ArrowRight className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
}
