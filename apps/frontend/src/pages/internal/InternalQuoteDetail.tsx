<<<<<<< HEAD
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
  printer: { name: string } | null;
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
        <button onClick={() => navigate('/internal/quotes')} className="btn-primary mt-6">
          View All Quote Items
=======
import { useState } from 'react';
import { useParams, Link, useNavigate } from 'react-router-dom';
import { useInternalQuoteStore } from '@/store/internalQuoteStore';
import {
  FileText,
  User,
  Building2,
  Mail,
  Calendar,
  Clock,
  CheckCircle,
  Send,
  Edit3,
  Download,
  ArrowLeft,
  Package,
  DollarSign,
  MessageSquare,
  ChevronDown,
  ChevronUp,
  XCircle,
} from 'lucide-react';
import { cn } from '@/lib/utils';

// Mock quote for demo
const mockQuote = {
  id: '1',
  quoteNumber: 'Q-2401-ABC1',
  status: 'pending_review' as const,
  customer: {
    name: 'John Smith',
    company: 'ACME Corporation',
    email: 'john@acmecorp.com',
  },
  items: [
    {
      id: '1',
      file: {
        id: '1',
        name: 'bracket_assembly.stl',
        size: 1024000,
        type: '.stl',
        url: '',
        uploadedAt: new Date(),
        geometryHash: 'abc123',
        volumeMm3: 15000,
        surfaceAreaMm2: 8500,
        boundingBox: [45, 60, 30] as [number, number, number],
        triangleCount: 1500,
        isManifold: true,
        analysisStatus: 'ready' as const,
      },
      config: {
        materialId: '1',
        color: 'White',
        infillPercent: 20,
        precisionId: '2',
        quantity: 10,
        printerId: '1',
        supportType: 'normal' as const,
      },
      pricing: {
        calculatedPrice: 4500,
        finalPrice: 4500,
        breakdown: {
          materialCost: 1200,
          machineTimeCost: 2400,
          supportCost: 300,
          laborCost: 200,
          overheadCost: 100,
        },
        margin: 1575,
        marginPercent: 35,
      },
      slicerOutput: {
        printTimeSeconds: 7200,
        filamentGrams: 42,
        filamentMeters: 14,
        layers: 150,
        supportVolumeMm3: 2000,
        infillVolumeMm3: 8000,
        shellVolumeMm3: 3000,
      },
      addedAt: new Date(),
    },
  ],
  customLineItems: [
    {
      id: '1',
      description: 'Design consultation',
      category: 'design' as const,
      quantity: 2,
      unitPrice: 500,
      totalPrice: 1000,
    },
  ],
  subtotal: 5500,
  discount: 275,
  discountPercent: 5,
  discountReason: 'Repeat customer discount',
  tax: 940,
  total: 6165,
  margin: 1925,
  marginPercent: 35,
  internalNotes: 'Customer is a repeat buyer. Offered 5% discount.',
  customerNotes: 'Please ensure all parts are individually packaged.',
  createdBy: 'Sales User 1',
  createdAt: new Date(Date.now() - 2 * 24 * 60 * 60 * 1000),
  updatedAt: new Date(),
  validUntil: new Date(Date.now() + 28 * 24 * 60 * 60 * 1000),
  revisions: [
    {
      id: '1',
      version: 1,
      changes: 'Initial quote created',
      createdBy: 'Sales User 1',
      createdAt: new Date(Date.now() - 2 * 24 * 60 * 60 * 1000),
    },
    {
      id: '2',
      version: 2,
      changes: 'Added 5% discount',
      createdBy: 'Sales User 1',
      createdAt: new Date(Date.now() - 1 * 24 * 60 * 60 * 1000),
    },
  ],
};

const statusConfig = {
  draft: { label: 'Draft', color: 'bg-muted text-muted-foreground' },
  pending_review: { label: 'Pending Review', color: 'bg-amber-500/10 text-amber-500' },
  approved: { label: 'Approved', color: 'bg-blue-500/10 text-blue-500' },
  sent: { label: 'Sent', color: 'bg-purple-500/10 text-purple-500' },
  accepted: { label: 'Accepted', color: 'bg-success/10 text-success' },
  rejected: { label: 'Rejected', color: 'bg-destructive/10 text-destructive' },
  expired: { label: 'Expired', color: 'bg-muted text-muted-foreground' },
};

export default function InternalQuoteDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { internalQuotes, loadQuote, approveQuote, sendToCustomer } = useInternalQuoteStore();
  const [expandedItems, setExpandedItems] = useState<Set<string>>(new Set());

  // Try to find in store, fallback to mock
  let quote = internalQuotes.find((q) => q.id === id);
  if (!quote && id === '1') {
    quote = mockQuote as any;
  }

  if (!quote) {
    return (
      <div className="max-w-2xl mx-auto text-center py-16">
        <div className="mx-auto h-20 w-20 rounded-2xl bg-muted flex items-center justify-center mb-6">
          <FileText className="h-10 w-10 text-muted-foreground" />
        </div>
        <h1 className="text-2xl font-bold text-foreground">Quote Not Found</h1>
        <p className="text-muted-foreground mt-2">
          This quote doesn't exist or has been deleted
        </p>
        <button onClick={() => navigate('/internal/quotes')} className="btn-primary mt-6">
          View All Quotes
>>>>>>> 0e844a61 (first commit)
        </button>
      </div>
    );
  }

<<<<<<< HEAD
  return (
    <div className="space-y-6">
      <div className="animate-fade-in">
        <Link to="/internal/quotes" className="text-sm text-muted-foreground hover:text-foreground flex items-center gap-1 mb-2">
          <ArrowLeft className="h-3 w-3" />
          Back to Quotes
        </Link>
        <div className="flex items-center justify-between">
=======
  const status = statusConfig[quote.status];

  const toggleItemExpand = (itemId: string) => {
    const newExpanded = new Set(expandedItems);
    if (newExpanded.has(itemId)) {
      newExpanded.delete(itemId);
    } else {
      newExpanded.add(itemId);
    }
    setExpandedItems(newExpanded);
  };

  const handleApprove = () => {
    approveQuote('Current User');
    navigate('/internal/quotes');
  };

  const handleSend = () => {
    sendToCustomer();
    navigate('/internal/quotes');
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="animate-fade-in">
          <Link
            to="/internal/quotes"
            className="text-sm text-muted-foreground hover:text-foreground flex items-center gap-1 mb-2"
          >
            <ArrowLeft className="h-3 w-3" />
            Back to Quotes
          </Link>
>>>>>>> 0e844a61 (first commit)
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <FileText className="h-5 w-5 text-primary" />
            </div>
            <div>
<<<<<<< HEAD
              <h1 className="text-2xl font-bold text-foreground font-mono">
                QI-{item.id.slice(0, 8).toUpperCase()}
              </h1>
              <p className="text-sm text-muted-foreground">
                Created { new Date(item.createdAt).toLocaleDateString() }
=======
              <div className="flex items-center gap-3">
                <h1 className="text-2xl font-bold text-foreground font-mono">
                  {quote.quoteNumber}
                </h1>
                <span className={cn('px-3 py-1 rounded-full text-xs font-medium', status.color)}>
                  {status.label}
                </span>
              </div>
              <p className="text-sm text-muted-foreground">
                Created {new Date(quote.createdAt).toLocaleDateString()} by {quote.createdBy}
>>>>>>> 0e844a61 (first commit)
              </p>
            </div>
          </div>
        </div>
<<<<<<< HEAD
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
=======

        <div className="flex gap-3">
          <button className="btn-secondary">
            <Edit3 className="h-4 w-4" />
            Edit
          </button>
          <button className="btn-secondary">
            <Download className="h-4 w-4" />
            Export PDF
          </button>
          <button onClick={handleSend} className="btn-primary">
            <Send className="h-4 w-4" />
            Send to Customer
          </button>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Main Content */}
        <div className="lg:col-span-2 space-y-6">
          {/* Customer Info */}
          <div className="card-industrial p-5">
            <h2 className="font-semibold text-foreground mb-4 flex items-center gap-2">
              <User className="h-4 w-4 text-primary" />
              Customer
            </h2>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="flex items-center gap-3">
                <User className="h-4 w-4 text-muted-foreground" />
                <div>
                  <p className="text-sm font-medium text-foreground">{quote.customer.name}</p>
                  <p className="text-xs text-muted-foreground">Contact</p>
                </div>
              </div>
              {quote.customer.company && (
                <div className="flex items-center gap-3">
                  <Building2 className="h-4 w-4 text-muted-foreground" />
                  <div>
                    <p className="text-sm font-medium text-foreground">
                      {quote.customer.company}
                    </p>
                    <p className="text-xs text-muted-foreground">Company</p>
                  </div>
                </div>
              )}
              <div className="flex items-center gap-3">
                <Mail className="h-4 w-4 text-muted-foreground" />
                <div>
                  <p className="text-sm font-medium text-foreground">{quote.customer.email}</p>
                  <p className="text-xs text-muted-foreground">Email</p>
                </div>
              </div>
              <div className="flex items-center gap-3">
                <Calendar className="h-4 w-4 text-muted-foreground" />
                <div>
                  <p className="text-sm font-medium text-foreground">
                    {new Date(quote.validUntil).toLocaleDateString()}
                  </p>
                  <p className="text-xs text-muted-foreground">Valid Until</p>
                </div>
              </div>
            </div>
          </div>

          {/* Quote Items */}
          <div className="card-industrial overflow-hidden">
            <div className="p-4 border-b border-border">
              <h2 className="font-semibold text-foreground flex items-center gap-2">
                <Package className="h-4 w-4 text-primary" />
                Items ({quote.items.length})
              </h2>
            </div>

            <div className="divide-y divide-border">
              {quote.items.map((item) => (
                <div key={item.id}>
                  <div
                    className="p-4 hover:bg-muted/30 cursor-pointer transition-colors"
                    onClick={() => toggleItemExpand(item.id)}
                  >
                    <div className="flex items-center gap-4">
                      <div className="h-12 w-12 rounded-lg bg-muted flex items-center justify-center shrink-0">
                        <Package className="h-5 w-5 text-muted-foreground" />
                      </div>
                      <div className="flex-1 min-w-0">
                        <p className="font-mono text-sm font-medium text-foreground truncate">
                          {item.file.name}
                        </p>
                        <p className="text-xs text-muted-foreground">
                          {item.config.color} • {item.config.infillPercent}% infill •{' '}
                          {(item.file.volumeMm3 / 1000).toFixed(1)} cm³
                        </p>
                      </div>
                      <div className="text-right">
                        <p className="font-mono font-semibold text-foreground">
                          ₹{item.pricing.finalPrice.toLocaleString()}
                        </p>
                        <p className="text-xs text-muted-foreground">
                          Qty: {item.config.quantity}
                        </p>
                      </div>
                      {expandedItems.has(item.id) ? (
                        <ChevronUp className="h-4 w-4 text-muted-foreground" />
                      ) : (
                        <ChevronDown className="h-4 w-4 text-muted-foreground" />
                      )}
                    </div>
                  </div>

                  {/* Expanded debug info */}
                  {expandedItems.has(item.id) && item.slicerOutput && (
                    <div className="px-4 pb-4">
                      <div className="p-4 rounded-lg bg-slate-900 border border-slate-800">
                        <div className="grid gap-4 sm:grid-cols-2">
                          <div>
                            <p className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                              Slicer Output
                            </p>
                            <div className="font-mono text-xs space-y-1">
                              <div className="flex justify-between">
                                <span className="text-slate-500">print_time</span>
                                <span className="text-cyan-400">
                                  {(item.slicerOutput.printTimeSeconds / 3600).toFixed(1)} hrs
                                </span>
                              </div>
                              <div className="flex justify-between">
                                <span className="text-slate-500">filament</span>
                                <span className="text-cyan-400">
                                  {item.slicerOutput.filamentGrams}g
                                </span>
                              </div>
                              <div className="flex justify-between">
                                <span className="text-slate-500">layers</span>
                                <span className="text-cyan-400">{item.slicerOutput.layers}</span>
                              </div>
                            </div>
                          </div>
                          <div>
                            <p className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                              Cost Breakdown
                            </p>
                            <div className="font-mono text-xs space-y-1">
                              <div className="flex justify-between">
                                <span className="text-slate-500">material</span>
                                <span className="text-emerald-400">
                                  ₹{item.pricing.breakdown.materialCost}
                                </span>
                              </div>
                              <div className="flex justify-between">
                                <span className="text-slate-500">machine</span>
                                <span className="text-emerald-400">
                                  ₹{item.pricing.breakdown.machineTimeCost}
                                </span>
                              </div>
                              <div className="flex justify-between">
                                <span className="text-slate-500">margin</span>
                                <span className="text-yellow-400">
                                  ₹{item.pricing.margin} ({item.pricing.marginPercent}%)
                                </span>
                              </div>
                            </div>
                          </div>
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              ))}
            </div>

            {/* Custom Line Items */}
            {quote.customLineItems.length > 0 && (
              <>
                <div className="p-4 border-t border-border bg-muted/20">
                  <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                    Additional Services
                  </p>
                </div>
                <div className="divide-y divide-border">
                  {quote.customLineItems.map((item) => (
                    <div key={item.id} className="flex items-center gap-4 p-4">
                      <div className="h-10 w-10 rounded-lg bg-muted flex items-center justify-center shrink-0">
                        <DollarSign className="h-4 w-4 text-muted-foreground" />
                      </div>
                      <div className="flex-1">
                        <p className="text-sm font-medium text-foreground">{item.description}</p>
                        <p className="text-xs text-muted-foreground capitalize">{item.category}</p>
                      </div>
                      <span className="text-xs text-muted-foreground">×{item.quantity}</span>
                      <span className="font-mono font-medium">
                        ₹{item.totalPrice.toLocaleString()}
                      </span>
                    </div>
                  ))}
                </div>
              </>
            )}
          </div>

          {/* Notes */}
          <div className="grid gap-4 sm:grid-cols-2">
            {quote.internalNotes && (
              <div className="card-industrial p-4">
                <h3 className="text-sm font-medium text-foreground flex items-center gap-2 mb-2">
                  <MessageSquare className="h-4 w-4 text-amber-500" />
                  Internal Notes
                </h3>
                <p className="text-sm text-muted-foreground">{quote.internalNotes}</p>
              </div>
            )}
            {quote.customerNotes && (
              <div className="card-industrial p-4">
                <h3 className="text-sm font-medium text-foreground flex items-center gap-2 mb-2">
                  <MessageSquare className="h-4 w-4 text-primary" />
                  Customer Notes
                </h3>
                <p className="text-sm text-muted-foreground">{quote.customerNotes}</p>
              </div>
            )}
          </div>

          {/* Revision History */}
          <div className="card-industrial p-5">
            <h2 className="font-semibold text-foreground mb-4 flex items-center gap-2">
              <Clock className="h-4 w-4 text-primary" />
              Revision History
            </h2>
            <div className="space-y-3">
              {quote.revisions.map((rev) => (
                <div key={rev.id} className="flex items-start gap-3">
                  <div className="h-6 w-6 rounded-full bg-muted flex items-center justify-center shrink-0 mt-0.5">
                    <span className="text-xs font-mono">v{rev.version}</span>
                  </div>
                  <div>
                    <p className="text-sm text-foreground">{rev.changes}</p>
                    <p className="text-xs text-muted-foreground">
                      {rev.createdBy} • {new Date(rev.createdAt).toLocaleString()}
                    </p>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* Sidebar - Summary */}
        <div className="space-y-4">
          <div className="card-industrial p-5 space-y-4 sticky top-6">
            <h2 className="font-semibold text-foreground">Quote Summary</h2>

            <div className="space-y-3 text-sm">
              <div className="flex justify-between">
                <span className="text-muted-foreground">Parts ({quote.items.length})</span>
                <span className="font-mono">
                  ₹{quote.items
                    .reduce((s, i) => s + i.pricing.finalPrice, 0)
                    .toLocaleString()}
                </span>
              </div>
              {quote.customLineItems.length > 0 && (
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Additional Services</span>
                  <span className="font-mono">
                    ₹{quote.customLineItems
                      .reduce((s, i) => s + i.totalPrice, 0)
                      .toLocaleString()}
                  </span>
                </div>
              )}
              <div className="flex justify-between pt-2 border-t border-border">
                <span className="text-muted-foreground">Subtotal</span>
                <span className="font-mono font-medium">
                  ₹{quote.subtotal.toLocaleString()}
                </span>
              </div>
              {quote.discount > 0 && (
                <div className="flex justify-between text-success">
                  <span>Discount ({quote.discountPercent}%)</span>
                  <span className="font-mono">-₹{quote.discount.toLocaleString()}</span>
                </div>
              )}
              <div className="flex justify-between">
                <span className="text-muted-foreground">GST (18%)</span>
                <span className="font-mono">₹{quote.tax.toLocaleString()}</span>
              </div>
              <div className="flex justify-between text-success">
                <span>Margin</span>
                <span className="font-mono">
                  ₹{quote.margin.toLocaleString()} ({quote.marginPercent}%)
                </span>
              </div>
            </div>

            <div className="pt-4 border-t border-border">
              <div className="flex justify-between items-center">
                <span className="font-semibold text-foreground">Total</span>
                <span className="font-mono font-bold text-2xl text-foreground">
                  ₹{quote.total.toLocaleString()}
                </span>
              </div>
            </div>

            <div className="space-y-2 pt-4">
              {quote.status === 'pending_review' && (
                <button onClick={handleApprove} className="w-full btn-primary">
                  <CheckCircle className="h-4 w-4" />
                  Approve Quote
                </button>
              )}
              <button className="w-full btn-secondary">
                <Edit3 className="h-4 w-4" />
                Edit Quote
              </button>
              <button onClick={handleSend} className="w-full btn-secondary">
                <Send className="h-4 w-4" />
                Send to Customer
              </button>
>>>>>>> 0e844a61 (first commit)
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
