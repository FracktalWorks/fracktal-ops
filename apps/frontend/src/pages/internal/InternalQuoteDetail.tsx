import { useState } from "react";
import { useParams, Link, useNavigate } from "react-router-dom";
import {
  FileText, User, Building2, Mail,
  ArrowLeft, Package, IndianRupee,
  Loader2, AlertCircle
} from "lucide-react";
import { sendQuote, sendQuoteGroup, extractErrorMessage } from "@/lib/api";
import { toast } from "@/hooks/use-toast";
import { useQuoteDetailQuery, useQuoteGroupQuery, useInvalidateInternalData } from "@/hooks/useInternalData";
import { formatINR } from "@/lib/money";

interface QuoteItem {
  id: string;
  quoteGroupId?: string | null;
  customer: { name: string; company?: string; email?: string | null } | null;
  order: {
    id: string;
    orderNumber: string;
    status?: string;
    contactEmail?: string | null;
    subtotal?: number | null;
    taxAmount?: number | null;
    deliveryCost?: number | null;
    totalAmount?: number | null;
  } | null;
  project?: {
    id: string;
    name: string;
    status?: string;
    customerEmail?: string | null;
  } | null;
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
}

// GET /api/quotes/groups/{id}: every part of one staff quote, and the
// quote's totals as the server computes them (quotes.py get_quote_group).
interface QuoteGroup {
  id: string;
  items: Pick<QuoteItem, 'id' | 'fileName' | 'material' | 'quantity' | 'calculatedPrice' | 'status'>[];
  partsSubtotal: number;
  customLineItems: { id?: string; description: string; quantity: number; totalPrice: number }[];
  discountPercent: number;
  discountReason?: string | null;
  discountAmount: number;
  taxAmount: number;
  shippingPrice: number;
  shippingIfDelivered?: boolean;
  total: number;
}

const PART_STATUS: Record<string, string> = {
  draft: 'Draft', sent: 'Sent', accepted: 'Accepted', rejected: 'Rejected', cancelled: 'Cancelled',
};

export default function InternalQuoteDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();

  const { data, isLoading: loading, error: queryError } = useQuoteDetailQuery(id);
  const item = (data || null) as QuoteItem | null;
  // A New-quote group has no order page, so this page lists its other parts.
  const { data: groupData } = useQuoteGroupQuery(item?.quoteGroupId);
  const group = (groupData || null) as QuoteGroup | null;
  const groupParts = group && Array.isArray(group.items) && group.items.length > 1 ? group.items : null;
  // calculatedPrice is the price of one unit; taxAmount is already for the
  // whole line. The backend totals a line as unit x quantity + tax +
  // shipping (quotes.py), so this page does the same (#555).
  const quantity = item?.quantity && item.quantity > 0 ? item.quantity : 1;
  const lineSubtotal = (item?.calculatedPrice || 0) * quantity;
  const partTotal = lineSubtotal + (item?.taxAmount || 0) + (item?.shippingPrice || 0);
  const error = queryError ? (queryError as Error).message || "Failed to load quote item" : null;
  const [sending, setSending] = useState(false);
  const { invalidateQuote, invalidateQuotes, invalidateOrder, invalidateOrders } = useInvalidateInternalData();

  const customerEmail = item?.customer?.email?.trim() || null;
  const recipientEmail =
    customerEmail ||
    item?.order?.contactEmail?.trim() ||
    item?.project?.customerEmail?.trim() ||
    null;
  const hasCustomerEmail = Boolean(recipientEmail);
  // A quote with no order is sent as a whole, one part or many, as the
  // builder's Save & Send does. Sending a part on its own marked only that
  // part sent and emailed /quote/{lineId}; the customer's Accept
  // (PATCH /groups/{lineId}/status) then answered 404, for a one-part quote
  // too. A part of an order is sent with its order, and a line with no group
  // id the single-part way.
  const groupPartCount = group && Array.isArray(group.items) ? group.items.length : null;
  const sendsGroup = Boolean(item?.quoteGroupId && !item?.order);

  const handleSend = async () => {
    if (!item?.id || !hasCustomerEmail) return;
    try {
      setSending(true);
      const result = sendsGroup ? await sendQuoteGroup(item.quoteGroupId!) : await sendQuote(item.id);
      // Refetch this item (status changed), the quotes list (and the group
      // under it), every part of the group, and any linked order.
      invalidateQuote(item.id);
      if (sendsGroup) group?.items?.forEach((p) => { if (p.id !== item.id) invalidateQuote(p.id); });
      invalidateQuotes();
      if (item.order?.id) {
        invalidateOrder(item.order.id);
        invalidateOrders();
      }
      // /send can 200 with status flipped to "sent" but no email actually
      // delivered if no customer/order/project had a resolvable address —
      // see quotes.py's emailSent field. Previously silent here.
      if (result && result.emailSent === false) {
        toast({ title: 'Marked sent, but nothing was emailed', description: 'This quote has no customer email on file, so nothing was emailed. Set a customer and resend.', variant: 'destructive', duration: Infinity });
      }
    } catch (err: any) {
      toast({ title: "Couldn't send the quote", description: extractErrorMessage(err, 'Please try again.'), variant: 'destructive' });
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
        <button onClick={() => navigate('/dashboard/orders')} className="btn-primary mt-6">
          Orders &amp; quotes
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="animate-fade-in">
        <Link to="/dashboard/orders" className="text-sm text-muted-foreground hover:text-foreground flex items-center gap-1 mb-2">
          <ArrowLeft className="h-3 w-3" />
          Back to Orders &amp; quotes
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
          <div className="flex flex-col items-end gap-1">
            {item.status === 'draft' && (
              <>
                <button 
                  className="btn-primary flex items-center gap-2 disabled:opacity-50 disabled:cursor-not-allowed"
                  onClick={handleSend}
                  disabled={sending || !hasCustomerEmail}
                  title={
                    !hasCustomerEmail
                      ? "Cannot send: this quote has no customer email"
                      : item.order
                        ? "Sends the complete quote for this order to the customer"
                        : sendsGroup
                          ? "Sends every part of this quote to the customer"
                          : undefined
                  }
                >
                  {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Mail className="h-4 w-4" />}
                  {sending
                    ? "Sending..."
                    : item.order
                      ? "Send Order Quote to Customer"
                      : sendsGroup && groupPartCount && groupPartCount > 1
                        ? `Send all ${groupPartCount} parts to customer`
                        : "Send to Customer"}
                </button>
                {!hasCustomerEmail && (
                  <p className="text-xs text-muted-foreground">
                    Add a customer email before sending this quote.
                  </p>
                )}
              </>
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
                {customerEmail ? (
                  <a href={`mailto:${customerEmail}`} className="text-primary hover:underline">
                    {customerEmail}
                  </a>
                ) : (
                  <p className="text-foreground">-</p>
                )}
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
                  // A New-quote quote has no order until the customer accepts
                  // it: accepting creates one (quotes.py). A rejected or
                  // cancelled one never gets an order.
                  <p className="text-muted-foreground" data-testid="quote-no-order">
                    {item.status === 'draft' || item.status === 'sent' ? 'Created when the customer accepts' : 'No order'}
                  </p>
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
                {item.material?.name ? (
                  <p className="text-foreground font-medium">{item.material.name}</p>
                ) : (
                  <p className="text-muted-foreground">Not set</p>
                )}
              </div>
              <div>
                <p className="text-xs text-muted-foreground uppercase font-medium mb-1">Quantity</p>
                <p className="text-foreground font-mono">{item.quantity}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground uppercase font-medium mb-1">Layers</p>
                <p className="text-foreground font-mono">{item.layers ? `${item.layers} layers` : '—'}</p>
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
          {groupParts && group && (
            // Every part of this quote. A quote made with New quote has no
            // order page until it is accepted, so its parts are listed here.
            <div className="card-industrial" data-testid="quote-group-parts">
              <div className="p-6 border-b border-border">
                <h2 className="text-lg font-semibold text-foreground flex items-center gap-2">
                  <Package className="h-5 w-5 text-primary" />
                  Parts in this quote ({groupParts.length})
                </h2>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border text-xs text-muted-foreground">
                      <th scope="col" className="px-6 py-2 text-left font-medium">Part</th>
                      <th scope="col" className="px-3 py-2 text-left font-medium">Material</th>
                      <th scope="col" className="px-3 py-2 text-right font-medium">Quantity</th>
                      <th scope="col" className="px-3 py-2 text-right font-medium">Unit price</th>
                      <th scope="col" className="px-3 py-2 text-right font-medium">Line total</th>
                      <th scope="col" className="px-6 py-2 text-left font-medium">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {groupParts.map((part, index) => {
                      const isCurrent = part.id === item.id;
                      const qty = part.quantity && part.quantity > 0 ? part.quantity : 1;
                      return (
                        <tr
                          key={part.id}
                          className={`border-b border-border/60 last:border-0 ${isCurrent ? 'bg-muted/40' : ''}`}
                          aria-current={isCurrent ? 'page' : undefined}
                          data-testid="quote-group-part"
                        >
                          <td className="px-6 py-3 [overflow-wrap:anywhere]">
                            <Link to={`/dashboard/quote/${part.id}`} className="text-primary hover:underline">
                              {part.fileName || `Part ${index + 1}`}
                            </Link>
                            {isCurrent && <span className="ml-2 text-xs text-muted-foreground">(this part)</span>}
                          </td>
                          <td className="px-3 py-3">
                            {part.material?.name || <span className="text-muted-foreground">Not set</span>}
                          </td>
                          <td className="px-3 py-3 text-right font-mono">{qty}</td>
                          <td className="px-3 py-3 text-right font-mono">{formatINR(part.calculatedPrice, false)}</td>
                          {/* Unit price x quantity, as the server totals a line (#555). */}
                          <td className="px-3 py-3 text-right font-mono">{formatINR((part.calculatedPrice || 0) * qty, false)}</td>
                          <td className="px-6 py-3">{PART_STATUS[part.status] || part.status}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              {/* The quote's totals exactly as the server gives them. */}
              <div className="p-6 border-t border-border space-y-2 text-sm" data-testid="quote-group-totals">
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Parts subtotal</span>
                  <span className="font-mono text-foreground" data-testid="quote-group-parts-subtotal">{formatINR(group.partsSubtotal, false)}</span>
                </div>
                {(group.customLineItems ?? []).map((c, i) => (
                  <div key={c.id || i} className="flex justify-between">
                    <span className="text-muted-foreground">{c.description}{c.quantity > 1 ? ` ×${c.quantity}` : ''}</span>
                    <span className="font-mono text-foreground">{formatINR(c.totalPrice, false)}</span>
                  </div>
                ))}
                {group.discountAmount > 0 && (
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">
                      Discount ({group.discountPercent}%{group.discountReason ? `, ${group.discountReason}` : ''})
                    </span>
                    <span className="font-mono text-foreground" data-testid="quote-group-discount">-{formatINR(group.discountAmount, false)}</span>
                  </div>
                )}
                <div className="flex justify-between">
                  <span className="text-muted-foreground">GST</span>
                  <span className="font-mono text-foreground" data-testid="quote-group-tax">{formatINR(group.taxAmount, false)}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">{group.shippingIfDelivered ? 'Delivery, if delivered' : 'Delivery'}</span>
                  <span className="font-mono text-foreground" data-testid="quote-group-shipping">{formatINR(group.shippingPrice, false)}</span>
                </div>
                <div className="pt-2 border-t border-border flex justify-between items-center">
                  <span className="font-semibold text-foreground">Quote total (incl. GST and delivery)</span>
                  <span className="font-mono font-bold text-foreground" data-testid="quote-group-total">{formatINR(group.total, false)}</span>
                </div>
              </div>
            </div>
          )}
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
              <span className="font-mono text-foreground" data-testid="quote-unit-price">{formatINR(item.calculatedPrice, false)}</span>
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
            <div className="flex justify-between items-center">
              <span className="text-sm text-muted-foreground">Tax</span>
              <span className="font-mono text-foreground" data-testid="quote-tax">{formatINR(item.taxAmount, false)}</span>
            </div>
            <div className="flex justify-between items-center">
              <span className="text-sm text-muted-foreground">Delivery</span>
              <span className="font-mono text-foreground" data-testid="quote-shipping">{formatINR(item.shippingPrice, false)}</span>
            </div>
            <div className="pt-4 border-t border-border flex justify-between items-center">
              <span className="font-semibold text-foreground">Total for this part</span>
              <span className="text-lg x-lg font-bold font-mono text-primary">
                <span data-testid="quote-line-total">{formatINR(partTotal, false)}</span>
              </span>
            </div>
            {item.order && typeof item.order.totalAmount === 'number' && (
              // A part of an order: the customer pays the order, which adds
              // the other parts, GST on the whole and the delivery cost (#564).
              <div className="rounded-md border border-border bg-muted/40 p-3 space-y-1.5" data-testid="quote-order-total">
                {typeof item.order.subtotal === 'number' &&
                  typeof item.order.taxAmount === 'number' &&
                  typeof item.order.deliveryCost === 'number' && (
                  <div className="space-y-1 text-xs border-b border-border/60 pb-1.5">
                    <div className="flex justify-between items-center">
                      <span className="text-muted-foreground">Order Subtotal</span>
                      <span className="font-mono text-foreground" data-testid="quote-order-subtotal">{formatINR(item.order.subtotal, false)}</span>
                    </div>
                    <div className="flex justify-between items-center">
                      <span className="text-muted-foreground">Order GST</span>
                      <span className="font-mono text-foreground" data-testid="quote-order-tax">{formatINR(item.order.taxAmount, false)}</span>
                    </div>
                    <div className="flex justify-between items-center">
                      <span className="text-muted-foreground">Order Delivery</span>
                      <span className="font-mono text-foreground" data-testid="quote-order-delivery">{formatINR(item.order.deliveryCost, false)}</span>
                    </div>
                  </div>
                )}
                <div className="flex justify-between items-center">
                  <span className="text-sm font-medium text-foreground">Order {item.order.orderNumber} total now</span>
                  <span className="font-mono font-semibold text-foreground">{formatINR(item.order.totalAmount, false)}</span>
                </div>
                <p className="text-xs text-muted-foreground" data-testid="quote-order-total-caption">
                  {/* Not "what the customer pays": an order awaiting review holds
                      unpriced parts at ₹0, and a cancelled one pays nothing. */}
                  The order's current total, all parts with GST and delivery
                  {item.order.status ? ` (order ${String(item.order.status).replace(/_/g, ' ')})` : ''}. Sending a new quote re-prices it.
                </p>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
