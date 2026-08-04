import { useState, useEffect } from "react";
import { useParams, Link, useNavigate } from "react-router-dom";
import {
  FileText, User, Building2, Mail,
  ArrowLeft, Package, IndianRupee,
  Loader2, AlertCircle
} from "lucide-react";
import { getAuthHeaders } from "@/lib/api";

const BACKEND = import.meta.env.VITE_BACKEND_URL || "http://localhost:8001";

interface QuoteItem {
  id: string;
  customer: { name: string; company?: string; email: string } | null;
  order: { orderNumber: string } | null;
  calculatedPrice: number;
  taxAmount: number;
  shippingPrice: number;
  createdAt: string;
  material: { name: string } | null;
  process: { name: string } | null;
  machine: { name: string } | null;
  quantity: number;
  supportType: string;
  supportDensity?: number;
  printTimeSeconds?: number;
  filamentGrams?: number;
  layers?: number;
  supportVolumeMm3?: number;
  infillVolumeMm3?: number;
  shellVolumeMm3?: number;
  folderPath?: string;
  materialCost?: number;
  machineTimeCost?: number;
  supportCost?: number;
  laborCost?: number;
  internalNotes?: string;
}

export default function InternalQuoteDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();

  const [item, setItem] = useState<QuoteItem | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchQuoteItem = async () => {
    if (!id) return;
    try {
      setLoading(true);
      setError(null);
      const res = await fetch(`${BACKEND}/api/quotes/${id}`, {
        headers: getAuthHeaders(),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setItem(data);
    } catch (err: any) {
      setError(err.message || "Failed to load quote item");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchQuoteItem();
  }, [id]);

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64 gap-3 text-muted-foreground">
        <Loader2 className="h-6 w-6 animate-spin" />
        Loading quote item…
      </div>
    );
  }

  if (error || !item) {
    return (
      <div className="max-w-2xl mx-auto text-center py-16">
        <div className="mx-auto h-20 w-20 rounded-2xl bg-muted flex items-center justify-center mb-6">
          <AlertCircle className="h-10 w-10 text-muted-foreground" />
        </div>
        <h1 className="text-2xl font-bold text-foreground">Quote Item Not Found</h1>
        <p className="text-muted-foreground mt-2">{ error || "This quote item doesn't exist" }</p>
        <button onClick={() => navigate('/dashboard/quotes')} className="btn-primary mt-6">
          View All Quote Items
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="animate-fade-in">
        <Link to="/dashboard/quotes" className="text-sm text-muted-foreground hover:text-foreground flex items-center gap-1 mb-2">
          <ArrowLeft className="h-3 w-3" />
          Back to Quotes
        </Link>
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <FileText className="h-5 w-5 text-primary" />
            </div>
            <div>
              <h1 className="text-2xl font-bold text-foreground font-mono">
                QI-{item.id.slice(0, 8).toUpperCase()}
              </h1>
              <p className="text-sm text-muted-foreground">
                Created { new Date(item.createdAt).toLocaleDateString() }
              </p>
            </div>
          </div>
        </div>
      </div>

      <div className="grid gap-6 md-lg:grid-cols-3">
        <div className="md-lg:col-span-2 space-y-6">
          <div className="card-industrial position-relative overflow-hidden">
            <div className="p-6 border-b border-border">
              <h2 className="text-lg font-semibold text-foreground flex items-center gap-2">
                <User className="h-5 w-5 text-primary" />
                Customer Information
              </h2>
            </div>
            <div className="p-6 grid gap-6 sm:grid-cols-2">
              <div>
                <p className="text-xs text-muted-foreground uppercase font-medium mb-1">Name</p>
                <p className="text-foreground font-medium">{item.customer?.name || '-' }</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground uppercase font-medium mb-1 flex items-center gap-1">
                  <Mail className="h-3 w-3" /> Email
                </p>
                <a href={`mailto:${item.customer?.email}`} className="text-primary hover:underline">
                  {item.customer?.email || '-' }
                </a>
              </div>
              <div>
                <p className="text-xs text-muted-foreground uppercase font-medium mb-1 flex items-center gap-1">
                  <Building2 className="h-3 w-3" /> Company
                </p>
                <p className="text-foreground">{item.customer?.company || '-' }</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground uppercase font-medium mb-1 flex items-center gap-1">
                  <Package className="h-3 w-3" /> Order
                </p>
                <p className="text-foreground">{item.order?.orderNumber || '-' }</p>
              </div>
            </div>
          </div>
          <div className="card-industrial">
            <div className="p-6 border-b border-border">
              <h2 className="text-lg font-semibold text-foreground flex items-center gap-2">
                <Package className="h-5 w-5 text-primary" />
                Item Details
              </h2>
            </div>
            <div className="p-6 grid gap-6 sm:grid-cols-2">
              <div>
                <p className="text-xs text-muted-foreground uppercase font-medium mb-1">Material</p>
                <p className="text-foreground font-medium">{item.material?.name || '-' }</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground uppercase font-medium mb-1">Quantity</p>
                <p className="text-foreground font-mono">{item.quantity}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground uppercase font-medium mb-1">Layers</p>
                <p className="text-foreground font-mono">{item.layers || '-'} layers</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground uppercase font-medium mb-1">Folder Path</p>
                <p className="text-foreground">{item.folderPath || '-' }</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground uppercase font-medium mb-1">Internal Notes</p>
                <p className="text-foreground">{item.internalNotes || '-' }</p>
              </div>
            </div>
          </div>
        </div>
        <div className="card-industrial h-fit sticky top-6">
          <div className="p-6 border-b border-border">
            <h2 className="text-lg font-semibold text-foreground flex items-center gap-2">
              <IndianRupee className="h-5 w-5 text-primary" />
              Financials
            </h2>
          </div>
          <div className="p-6 space-y-4">
            <div className="flex justify-between items-center">
              <span className="text-sm text-muted-foreground">Calculated Price</span>
              <span className="font-mono text-foreground">₹{(item.calculatedPrice || 0).toLocaleString()}</span>
            </div>
            <div className="flex justify-between items-center">
              <span className="text-sm text-muted-foreground">Tax</span>
              <span className="font-mono text-foreground">₹{(item.taxAmount || 0).toLocaleString()}</span>
            </div>
            <div className="flex justify-between items-center">
              <span className="text-sm text-muted-foreground">Shipping</span>
              <span className="font-mono text-foreground">₹{(item.shippingPrice || 0).toLocaleString()}</span>
            </div>
            <div className="pt-4 border-t border-border flex justify-between items-center">
              <span className="font-semibold text-foreground">Total</span>
              <span className="text-lg x-lg font-bold font-mono text-primary">
                ₹{((item.calculatedPrice || 0) + (item.taxAmount || 0) + (item.shippingPrice || 0)).toLocaleString()}
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
