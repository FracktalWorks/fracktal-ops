import { useState } from "react";
import { useParams, Link, useNavigate } from "react-router-dom";
import {
  FileText, User, Building2, Mail,
  ArrowLeft, Package, IndianRupee,
  Loader2, AlertCircle
} from "lucide-react";
import { sendQuote } from "@/lib/api";
import { formatINR } from "@/lib/money";
import { useQuoteDetailQuery, useInvalidateInternalData } from "@/hooks/useInternalData";

interface QuoteItem {
  id: string;
  customer: { name: string; company?: string; email: string } | null;
  order: { id: string; orderNumber: string } | null;
  fileName?: string | null;
  configJson?: { pricedBy?: { name?: string | null } | null } | null;
  pricedByHand?: boolean;
  excludedParts?: { fileName: string | null; reason: string }[];
  calculatedPrice: number;
  taxAmount: number;
  shippingPrice: number;
  createdAt: string;
  status: string;
  statusUpdatedAt: string | null;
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
  orderSummary?: {
    orderId: string;
    orderNumber: string;
    partCount: number;
    subtotal: number;
    taxAmount: number;
    deliveryCost: number;
    totalAmount: number;
  } | null;
}

export default function InternalQuoteDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();

  const { data, isLoading: loading, error: queryError } = useQuoteDetailQuery(id);
  const item = (data || null) as QuoteItem | null;
  // calculatedPrice is the price of one unit; taxAmount is already for the
  // whole line. The backend totals a line as unit x quantity + tax +
  // shipping (quotes.py), so this page does the same (#555).
  const quantity = item?.quantity && item.quantity > 0 ? item.quantity : 1;
  const lineSubtotal = (item?.calculatedPrice || 0) * quantity;
  const error = queryError ? (queryError as Error).message || "Failed to load quote item" : null;
  const [sending, setSending] = useState(false);
  const { invalidateQuote, invalidateQuotes } = useInvalidateInternalData();

  const handleSend = async () => {
    if (!item?.id) return;
    try {
      setSending(true);
      const result = await sendQuote(item.id);
      // Refetch this item (status changed) and the list it appears in.
      invalidateQuote(item.id);
      invalidateQuotes();
      // /send can 200 with status flipped to "sent" but no email actually
      // delivered if no customer/order/project had a resolvable address —
      // see quotes.py's emailSent field. Previously silent here.
      if (result && result.emailSent === false) {
        alert('Marked sent, but this quote has no customer email on file — nothing was actually emailed. Set a customer and resend.');
      }
    } catch (err: any) {
      alert(`Failed to send quote: ${err.message || 'Unknown error'}`);
    } finally {
      setSending(false);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64 gap-3 text-muted-foreground">
        <Loader2 className="h-6 w-6 animate-spin" />
        Loading the part…
      </div>
    );
  }

  if (error || !item) {
    return (
      <div className="max-w-2xl mx-auto text-center py-16">
        <div className="mx-auto h-20 w-20 rounded-2xl bg-muted flex items-center justify-center mb-6">
          <AlertCircle className="h-10 w-10 text-muted-foreground" />
        </div>
        <h1 className="text-2xl font-bold text-foreground">Part not found</h1>
        <p className="text-muted-foreground mt-2">{ error || "This quote item doesn't exist" }</p>
        <button onClick={() => navigate('/dashboard/quotes')} className="btn-primary mt-6">
          All Quotes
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
              <div className="flex items-center gap-3">
                <h1 className="text-2xl font-bold text-foreground font-mono">
                  QI-{item.id.slice(0, 8).toUpperCase()}
                </h1>
                <span className={`px-2 py-1 text-xs font-semibold rounded-full ${
                  item.status === 'draft' ? 'bg-gray-500/20 text-gray-400' :
                  item.status === 'sent' ? 'bg-blue-500/20 text-blue-400' :
                  item.status === 'accepted' ? 'bg-green-500/20 text-green-400' :
                  'bg-red-500/20 text-red-400'
                }`}>
                  {item.status.toUpperCase()}
                </span>
              </div>
              <p className="text-sm text-muted-foreground">
                Created { new Date(item.createdAt).toLocaleDateString() }
                {item.statusUpdatedAt && ` • Status updated ${new Date(item.statusUpdatedAt).toLocaleDateString()}`}
              </p>
            </div>
          </div>
          <div>
            {item.status === 'draft' && (
              <button 
                className="btn-primary flex items-center gap-2"
                onClick={handleSend}
                disabled={sending}
              >
                {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Mail className="h-4 w-4" />}
                {sending ? "Sending..." : "Send to Customer"}
              </button>
            )}
          </div>
        </div>
      </div>

      {/* min-w-0 + overflow-wrap: a grid cell otherwise grows to fit its
          longest unbroken word, so a long link/email/note ran past the card
          edge (found 2026-10-23, the "Folder path" link). */}
      <div className="grid gap-6 md-lg:grid-cols-3 [&>*]:min-w-0">
        <div className="md-lg:col-span-2 space-y-6">
          <div className="card-industrial position-relative overflow-hidden">
            <div className="p-6 border-b border-border">
              <h2 className="text-lg font-semibold text-foreground flex items-center gap-2">
                <User className="h-5 w-5 text-primary" />
                Customer Information
              </h2>
            </div>
            <div className="p-6 grid gap-6 sm:grid-cols-2 [&>*]:min-w-0 [overflow-wrap:anywhere]">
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
                <p className="text-foreground">{item.customer?.company || <span className="text-muted-foreground">Not provided</span>}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground uppercase font-medium mb-1 flex items-center gap-1">
                  <Package className="h-3 w-3" /> Order
                </p>
                {/* This page is one part; the order page has every part of the request (#433). */}
                {item.order ? (
                  <Link to={`/dashboard/orders/${item.order.id}`} className="text-primary hover:underline">
                    {item.order.orderNumber} (all parts)
                  </Link>
                ) : (
                  <p className="text-foreground">-</p>
                )}
              </div>
            </div>
          </div>
          <div className="card-industrial">
            <div className="p-6 border-b border-border">
              <h2 className="text-lg font-semibold text-foreground flex items-center gap-2">
                <Package className="h-5 w-5 text-primary" />
                Part details
              </h2>
            </div>
            <div className="p-6 grid gap-6 sm:grid-cols-2 [&>*]:min-w-0 [overflow-wrap:anywhere]">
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
                <p className="text-xs text-muted-foreground uppercase font-medium mb-1">Model file</p>
                {/* The stored path is a signed download link, not something to read (#433). */}
                {item.folderPath ? (
                  <a href={item.folderPath} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline" data-testid="model-file-link">
                    {item.fileName || 'Download model'}
                  </a>
                ) : (
                  <p className="text-foreground">-</p>
                )}
              </div>
              <div>
                <p className="text-xs text-muted-foreground uppercase font-medium mb-1">Internal Notes</p>
                <p className="text-foreground whitespace-pre-wrap">{item.internalNotes || '-' }</p>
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
              <span className="text-sm text-muted-foreground">
                {item.pricedByHand ? 'Unit price (entered by hand)' : 'Unit price'}
              </span>
              <span className="font-mono text-foreground" data-testid="quote-unit-price">{formatINR(item.calculatedPrice || 0, false)}</span>
            </div>
            <div className="flex justify-between items-center">
              <span className="text-sm text-muted-foreground">Subtotal ({quantity} × unit price)</span>
              <span className="font-mono text-foreground" data-testid="quote-line-subtotal">{formatINR(lineSubtotal, false)}</span>
            </div>
            {item.pricedByHand && (
              <p className="text-xs text-muted-foreground" data-testid="priced-by-hand">
                Priced by hand{item.configJson?.pricedBy?.name ? ` by ${item.configJson.pricedBy.name}` : ''}, not from a slice.
              </p>
            )}
            {(item.excludedParts?.length ?? 0) > 0 && (
              <div className="text-xs text-muted-foreground space-y-1">
                <p className="font-medium text-foreground">Left out of this quote</p>
                {item.excludedParts!.map((p, i) => (
                  <p key={i}><span className="text-foreground">{p.fileName || 'A part'}</span>: {p.reason}</p>
                ))}
              </div>
            )}
            {item.orderSummary && item.orderSummary.partCount > 1 ? (
              <>
                <div className="flex justify-between items-center">
                  <span className="text-sm text-muted-foreground">Line Tax</span>
                  <span className="font-mono text-foreground" data-testid="quote-line-tax">{formatINR(item.taxAmount || 0, false)}</span>
                </div>
                <div className="pt-4 border-t border-border space-y-3" data-testid="order-summary-totals">
                  <div className="flex justify-between items-center">
                    <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      Order Totals ({item.orderSummary.partCount} parts)
                    </span>
                    <Link to={`/dashboard/orders/${item.orderSummary.orderId}`} className="text-xs text-primary hover:underline">
                      Order {item.orderSummary.orderNumber}
                    </Link>
                  </div>
                  <div className="flex justify-between items-center">
                    <span className="text-sm text-muted-foreground">Order Subtotal</span>
                    <span className="font-mono text-foreground" data-testid="order-summary-subtotal">{formatINR(item.orderSummary.subtotal, false)}</span>
                  </div>
                  <div className="flex justify-between items-center">
                    <span className="text-sm text-muted-foreground">Order Tax</span>
                    <span className="font-mono text-foreground" data-testid="order-summary-tax">{formatINR(item.orderSummary.taxAmount, false)}</span>
                  </div>
                  <div className="flex justify-between items-center">
                    <span className="text-sm text-muted-foreground">Order Delivery</span>
                    <span className="font-mono text-foreground" data-testid="order-summary-delivery">{formatINR(item.orderSummary.deliveryCost, false)}</span>
                  </div>
                  <div className="pt-3 border-t border-border flex justify-between items-center">
                    <span className="font-semibold text-foreground">Order Total</span>
                    <span className="text-lg font-bold font-mono text-primary" data-testid="order-summary-total">
                      {formatINR(item.orderSummary.totalAmount, false)}
                    </span>
                  </div>
                </div>
              </>
            ) : item.orderSummary ? (
              <>
                <div className="flex justify-between items-center">
                  <span className="text-sm text-muted-foreground">Tax</span>
                  <span className="font-mono text-foreground" data-testid="quote-line-tax">{formatINR(item.orderSummary.taxAmount, false)}</span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-sm text-muted-foreground">Delivery</span>
                  <span className="font-mono text-foreground" data-testid="quote-line-shipping">{formatINR(item.orderSummary.deliveryCost, false)}</span>
                </div>
                <div className="pt-4 border-t border-border flex justify-between items-center">
                  <div>
                    <span className="font-semibold text-foreground">Total</span>
                    <Link to={`/dashboard/orders/${item.orderSummary.orderId}`} className="block text-xs text-primary hover:underline">
                      Order {item.orderSummary.orderNumber}
                    </Link>
                  </div>
                  <span className="text-lg font-bold font-mono text-primary">
                    <span data-testid="quote-line-total">{formatINR(item.orderSummary.totalAmount, false)}</span>
                  </span>
                </div>
              </>
            ) : (
              <>
                <div className="flex justify-between items-center">
                  <span className="text-sm text-muted-foreground">Tax</span>
                  <span className="font-mono text-foreground" data-testid="quote-line-tax">{formatINR(item.taxAmount || 0, false)}</span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-sm text-muted-foreground">Shipping</span>
                  <span className="font-mono text-foreground" data-testid="quote-line-shipping">{formatINR(item.shippingPrice || 0, false)}</span>
                </div>
                <div className="pt-4 border-t border-border flex justify-between items-center">
                  <span className="font-semibold text-foreground">Total</span>
                  <span className="text-lg font-bold font-mono text-primary">
                    <span data-testid="quote-line-total">{formatINR(lineSubtotal + (item.taxAmount || 0) + (item.shippingPrice || 0), false)}</span>
                  </span>
                </div>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
