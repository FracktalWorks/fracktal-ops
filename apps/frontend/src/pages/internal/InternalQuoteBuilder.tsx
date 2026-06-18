import { useState, useCallback, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useInternalQuoteStore } from '@/store/internalQuoteStore';
import { useAdminStore } from '@/store/adminStore';
import { InternalJobCard } from '@/components/internal/InternalJobCard';
import type { AnalyzedFile } from '@/types/customer';
import {
  FileText,
  Plus,
  Package,
  Save,
  Send,
  User,
  DollarSign,
  Percent,
  MessageSquare,
  ArrowRight,
  Loader2,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { analyzeSTLFile } from '@/lib/stlAnalyzer';
import { uploadFiles, analyzeFile } from '@/lib/api';
import { useSearchParams } from 'react-router-dom';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

const ACCEPTED_TYPES = ['.stl', '.step', '.stp', '.3mf', '.obj', '.iges', '.igs'];
const MAX_FILE_SIZE = 40 * 1024 * 1024;

export default function InternalQuoteBuilder() {
  const navigate = useNavigate();
  const {
    currentInternalQuote,
    createQuote,
    updateQuote,
    addItemsToQuote,
    removeItemFromQuote,
    updateItemConfig,
    calculateItemPricing,
    addCustomLineItem,
    setDiscount,
    recalculateTotals,
    saveQuoteDraft,
    sendToCustomer,
    updateItemFile,
  } = useInternalQuoteStore();

  const { printers, processes } = useAdminStore();

  const [searchParams] = useSearchParams();
  const orderId = searchParams.get('orderId');

  const [isLoadingOrder, setIsLoadingOrder] = useState(false);
  const [showAddLineItem, setShowAddLineItem] = useState(false);
  const [newLineItem, setNewLineItem] = useState({
    description: '',
    quantity: 1,
    unitPrice: 0,
    category: 'other' as const,
  });

  // Create quote on mount if none exists, or fetch order
  useEffect(() => {
    if (!currentInternalQuote) {
      createQuote();
    }
    
    if (orderId && (!currentInternalQuote || currentInternalQuote.items.length === 0)) {
      const fetchOrderForQuote = async () => {
        setIsLoadingOrder(true);
        try {
          const res = await fetch(`${BACKEND}/api/customers/orders/${orderId}`);
          if (!res.ok) throw new Error('Failed to load order');
          const order = await res.json();
          
          // Populate customer
          if (order.customer) {
            updateQuote({
              customer: {
                name: order.customer.name || '',
                email: order.customer.email || '',
                company: order.customer.company || '',
              }
            });
          }
          
          // Map order items to AnalyzedFiles
          if (order.items && order.items.length > 0) {
            const mappedFiles: AnalyzedFile[] = order.items.map((item: any) => {
              const url = item.folderPath || item.jobItem?.file?.url || '';
              const fileName = item.fileName || item.jobItem?.file?.originalName || 'unknown.stl';
              
              return {
                id: item.id, // we can use the order item ID
                name: fileName,
                size: 0,
                type: '.' + fileName.split('.').pop()?.toLowerCase(),
                url,
                uploadedAt: new Date(),
                geometryHash: '',
                volumeMm3: 0,
                surfaceAreaMm2: 0,
                boundingBox: [10, 10, 10],
                triangleCount: 0,
                isManifold: true,
                analysisStatus: 'ready' as const,
              };
            });
            
            addItemsToQuote(mappedFiles);
            
            // Set configs for each item
            order.items.forEach((item: any) => {
              const materialId = item.jobItem?.materialId || '1'; // Default or from order
              updateItemConfig(item.id, {
                materialId: materialId,
                color: item.color || item.jobItem?.color || 'White',
                infillPercent: item.jobItem?.infillOption?.percent || 20,
                quantity: item.quantity,
              });
            });
          }
          
        } catch (err) {
          console.error("Error fetching order for quote:", err);
        } finally {
          setIsLoadingOrder(false);
        }
      };
      
      fetchOrderForQuote();
    }
  }, [orderId]);

  // File upload handler removed as requested

  const handleAddLineItem = () => {
    if (!newLineItem.description || newLineItem.unitPrice <= 0) return;

    addCustomLineItem({
      ...newLineItem,
      totalPrice: newLineItem.quantity * newLineItem.unitPrice,
    });

    setNewLineItem({ description: '', quantity: 1, unitPrice: 0, category: 'other' });
    setShowAddLineItem(false);
  };

  const handleAnalyzeItem = async (itemId: string, url: string, filename: string) => {
    try {
      // Extract the stored filename from the Supabase URL
      const storedFilename = url.split('/').pop() || '';
      
      // Fetch the file through our backend proxy to avoid CORS/permissions issues
      const proxyUrl = `${BACKEND}/api/files/${storedFilename}`;
      const response = await fetch(proxyUrl);
      
      if (!response.ok) throw new Error(`Failed to download file: ${response.statusText}`);
      // Ensure the filename has the correct extension for the slicer service
      let finalFilename = filename;
      if (!finalFilename.toLowerCase().endsWith('.stl')) {
        const ext = storedFilename.split('.').pop();
        if (ext) finalFilename = `${filename}.${ext}`;
        else finalFilename = `${filename}.stl`; // fallback
      }

      const blob = await response.blob();
      const file = new File([blob], finalFilename, { type: 'application/octet-stream' });

      // Call slicer API
      const result = await analyzeFile({ file });
      
      // Update item with real geometry
      updateItemFile(itemId, {
        volumeMm3: result.geometry.volumeMm3,
        surfaceAreaMm2: result.geometry.surfaceAreaMm2,
        boundingBox: result.geometry.boundingBox,
        triangleCount: result.geometry.triangleCount,
        isManifold: result.geometry.isManifold,
        geometryHash: result.geometry.geometryHash,
      });
    } catch (err) {
      console.error("Analyze failed:", err);
      alert("Failed to analyze part. See console for details.");
    }
  };

  const handleSaveDraft = () => {
    saveQuoteDraft();
    navigate('/internal/quotes');
  };

  const handleSend = () => {
    sendToCustomer();
    navigate('/internal/quotes');
  };

  const [isCalculating, setIsCalculating] = useState(false);

  const handleCalculate = async () => {
    // Save draft first, then call calculate
    try {
      setIsCalculating(true);
      // Wait, we can't easily get the saved quote ID here unless saveQuoteDraft returns it.
      // Let's modify saveQuoteDraft to return the ID if we need to, but for now we'll just save it.
      // Actually, since we need to call calculate on a SAVED quote, we should first save it via API here directly 
      // or modify the internalQuoteStore to handle `saveAndCalculate`.
      // Let's just create the quote via API directly here to ensure we have the ID!
      
      const res = await fetch(`${BACKEND}/api/quotes/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          customerId: 'test-customer-id', // need real ID if possible!
          createdById: 'test-user-id',
          validUntil: new Date(Date.now() + 30 * 24 * 60 * 60 * 1000).toISOString(),
          internalNotes: currentInternalQuote.internalNotes,
          customerNotes: currentInternalQuote.customerNotes,
          subtotal: currentInternalQuote.subtotal,
          taxAmount: currentInternalQuote.tax,
          totalAmount: currentInternalQuote.total,
          discountAmount: currentInternalQuote.discount,
          lineItems: currentInternalQuote.items.map(i => ({
            quantity: i.config.quantity,
            label: i.file.name,
            folderPath: i.file.url,
            materialId: i.config.materialId,
            color: i.config.color,
            infillOptionId: 'infill-id', // fallback
            supportType: 'none',
          }))
        })
      });
      
      const newQuote = await res.json();
      
      // Now calculate
      await fetch(`${BACKEND}/api/quotes/${newQuote.id}/calculate`, {
        method: 'POST'
      });
      
      // Navigate to quote detail page
      navigate(`/internal/quote/${newQuote.id}`);
      
    } catch (err) {
      console.error(err);
      alert('Failed to calculate quote');
    } finally {
      setIsCalculating(false);
    }
  };

  if (!currentInternalQuote || isLoadingOrder) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="h-8 w-8 animate-spin text-primary" />
        <span className="ml-2 text-muted-foreground">Loading quote data...</span>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="animate-fade-in">
          <div className="flex items-center gap-3 mb-1">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <FileText className="h-5 w-5 text-primary" />
            </div>
            <div>
              <h1 className="text-3xl font-bold text-foreground">New Quote</h1>
              <p className="text-sm text-muted-foreground font-mono">
                {currentInternalQuote.quoteNumber}
              </p>
            </div>
          </div>
        </div>
        <div className="flex gap-3">
          <button onClick={handleSaveDraft} className="btn-secondary">
            <Save className="h-4 w-4" />
            Save Draft
          </button>
          <button onClick={handleSend} className="btn-primary group">
            <Send className="h-4 w-4" />
            Send to Customer
            <ArrowRight className="h-4 w-4 opacity-0 -ml-2 group-hover:opacity-100 group-hover:ml-0 transition-all" />
          </button>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Main Content */}
        <div className="lg:col-span-2 space-y-6">
          {/* Customer Info */}
          <div className="card-industrial p-5 space-y-4">
            <h2 className="font-semibold text-foreground flex items-center gap-2">
              <User className="h-4 w-4 text-primary" />
              Customer Information
            </h2>
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label className="text-sm font-medium text-foreground">
                  Customer Name *
                </label>
                <input
                  type="text"
                  value={currentInternalQuote.customer.name}
                  onChange={(e) =>
                    updateQuote({
                      customer: { ...currentInternalQuote.customer, name: e.target.value },
                    })
                  }
                  className="input-field mt-1.5"
                  placeholder="John Doe"
                />
              </div>
              <div>
                <label className="text-sm font-medium text-foreground">Company</label>
                <input
                  type="text"
                  value={currentInternalQuote.customer.company || ''}
                  onChange={(e) =>
                    updateQuote({
                      customer: { ...currentInternalQuote.customer, company: e.target.value },
                    })
                  }
                  className="input-field mt-1.5"
                  placeholder="ACME Corp"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="text-sm font-medium text-foreground">Email *</label>
                <input
                  type="email"
                  value={currentInternalQuote.customer.email}
                  onChange={(e) =>
                    updateQuote({
                      customer: { ...currentInternalQuote.customer, email: e.target.value },
                    })
                  }
                  className="input-field mt-1.5"
                  placeholder="customer@example.com"
                />
              </div>
            </div>
          </div>

          {/* File Upload / Items List */}
          <div className="card-industrial p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold text-foreground flex items-center gap-2">
                <Package className="h-4 w-4 text-primary" />
                Parts ({currentInternalQuote.items.length})
              </h2>
            </div>

            {/* Job Items */}
            {currentInternalQuote.items.length > 0 ? (
              <div className="space-y-4">
                {currentInternalQuote.items.map((item) => (
                  <InternalJobCard
                    key={item.id}
                    item={item}
                    printers={printers}
                    processes={processes}
                    onRemove={() => removeItemFromQuote(item.id)}
                    onUpdateConfig={(config) => {
                      updateItemConfig(item.id, config);
                      calculateItemPricing(item.id);
                    }}
                    onAnalyze={item.file.url ? () => handleAnalyzeItem(item.id, item.file.url, item.file.name) : undefined}
                  />
                ))}
              </div>
            ) : (
              <div className="text-center py-8 border-2 border-dashed border-border rounded-lg">
                <Package className="h-8 w-8 text-muted-foreground mx-auto mb-2" />
                <p className="text-sm text-muted-foreground">
                  No parts loaded. Create a quote from an existing order.
                </p>
              </div>
            )}
          </div>

          {/* Custom Line Items */}
          <div className="card-industrial p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold text-foreground flex items-center gap-2">
                <DollarSign className="h-4 w-4 text-primary" />
                Additional Services
              </h2>
              <button
                onClick={() => setShowAddLineItem(true)}
                className="btn-secondary text-xs"
              >
                <Plus className="h-3 w-3" />
                Add Line Item
              </button>
            </div>

            {showAddLineItem && (
              <div className="p-4 rounded-lg bg-muted/30 border border-border space-y-3">
                <div className="grid gap-3 sm:grid-cols-4">
                  <div className="sm:col-span-2">
                    <input
                      type="text"
                      value={newLineItem.description}
                      onChange={(e) =>
                        setNewLineItem({ ...newLineItem, description: e.target.value })
                      }
                      className="input-field"
                      placeholder="Description"
                    />
                  </div>
                  <div>
                    <input
                      type="number"
                      value={newLineItem.quantity}
                      onChange={(e) =>
                        setNewLineItem({
                          ...newLineItem,
                          quantity: parseInt(e.target.value) || 1,
                        })
                      }
                      className="input-field"
                      placeholder="Qty"
                      min={1}
                    />
                  </div>
                  <div>
                    <input
                      type="number"
                      value={newLineItem.unitPrice || ''}
                      onChange={(e) =>
                        setNewLineItem({
                          ...newLineItem,
                          unitPrice: parseFloat(e.target.value) || 0,
                        })
                      }
                      className="input-field"
                      placeholder="Price"
                    />
                  </div>
                </div>
                <div className="flex gap-2">
                  <select
                    value={newLineItem.category}
                    onChange={(e) =>
                      setNewLineItem({ ...newLineItem, category: e.target.value as any })
                    }
                    className="input-field"
                  >
                    <option value="design">Design Fee</option>
                    <option value="assembly">Assembly</option>
                    <option value="finishing">Finishing</option>
                    <option value="shipping">Shipping</option>
                    <option value="rush">Rush Fee</option>
                    <option value="other">Other</option>
                  </select>
                  <button onClick={handleAddLineItem} className="btn-primary text-xs">
                    Add
                  </button>
                  <button
                    onClick={() => setShowAddLineItem(false)}
                    className="btn-secondary text-xs"
                  >
                    Cancel
                  </button>
                </div>
              </div>
            )}

            {currentInternalQuote.customLineItems.map((item) => (
              <div
                key={item.id}
                className="flex items-center gap-4 p-3 rounded-lg bg-muted/30"
              >
                <div className="flex-1">
                  <p className="text-sm font-medium text-foreground">{item.description}</p>
                  <p className="text-xs text-muted-foreground capitalize">{item.category}</p>
                </div>
                <span className="text-xs text-muted-foreground">×{item.quantity}</span>
                <span className="font-mono text-sm">₹{item.totalPrice.toLocaleString()}</span>
              </div>
            ))}
          </div>

          {/* Notes */}
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="card-industrial p-5 space-y-3">
              <h3 className="font-medium text-foreground flex items-center gap-2">
                <MessageSquare className="h-4 w-4 text-amber-500" />
                Internal Notes
              </h3>
              <textarea
                value={currentInternalQuote.internalNotes || ''}
                onChange={(e) => updateQuote({ internalNotes: e.target.value })}
                className="input-field min-h-[100px] resize-none"
                placeholder="Notes visible only to team..."
              />
            </div>
            <div className="card-industrial p-5 space-y-3">
              <h3 className="font-medium text-foreground flex items-center gap-2">
                <MessageSquare className="h-4 w-4 text-primary" />
                Customer Notes
              </h3>
              <textarea
                value={currentInternalQuote.customerNotes || ''}
                onChange={(e) => updateQuote({ customerNotes: e.target.value })}
                className="input-field min-h-[100px] resize-none"
                placeholder="Notes visible to customer..."
              />
            </div>
          </div>
        </div>

        {/* Sidebar - Pricing Summary */}
        <div className="space-y-4">
          <div className="card-industrial p-5 space-y-4 sticky top-6">
            <h2 className="font-semibold text-foreground">Quote Summary</h2>

            {/* Items breakdown */}
            <div className="space-y-2 text-sm">
              <div className="flex justify-between">
                <span className="text-muted-foreground">
                  Parts ({currentInternalQuote.items.length})
                </span>
                <span className="font-mono">
                  ₹{currentInternalQuote.items
                    .reduce((sum, item) => sum + item.pricing.finalPrice, 0)
                    .toLocaleString()}
                </span>
              </div>
              {currentInternalQuote.customLineItems.length > 0 && (
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Additional Services</span>
                  <span className="font-mono">
                    ₹{currentInternalQuote.customLineItems
                      .reduce((sum, item) => sum + item.totalPrice, 0)
                      .toLocaleString()}
                  </span>
                </div>
              )}
              <div className="flex justify-between pt-2 border-t border-border">
                <span className="text-muted-foreground">Subtotal</span>
                <span className="font-mono font-medium">
                  ₹{currentInternalQuote.subtotal.toLocaleString()}
                </span>
              </div>
            </div>

            {/* Discount */}
            <div className="space-y-2">
              <label className="text-sm font-medium text-foreground flex items-center gap-2">
                <Percent className="h-3 w-3" />
                Discount
              </label>
              <div className="flex gap-2">
                <input
                  type="number"
                  value={currentInternalQuote.discountPercent || ''}
                  onChange={(e) => setDiscount(parseFloat(e.target.value) || 0)}
                  className="input-field w-20"
                  placeholder="0"
                  min={0}
                  max={100}
                />
                <span className="flex items-center text-muted-foreground">%</span>
              </div>
              {currentInternalQuote.discountPercent > 0 && (
                <input
                  type="text"
                  value={currentInternalQuote.discountReason || ''}
                  onChange={(e) => updateQuote({ discountReason: e.target.value })}
                  className="input-field text-xs"
                  placeholder="Reason for discount..."
                />
              )}
            </div>

            {/* Totals */}
            <div className="space-y-2 text-sm pt-4 border-t border-border">
              {currentInternalQuote.discount > 0 && (
                <div className="flex justify-between text-success">
                  <span>Discount ({currentInternalQuote.discountPercent}%)</span>
                  <span className="font-mono">
                    -₹{currentInternalQuote.discount.toLocaleString()}
                  </span>
                </div>
              )}
              <div className="flex justify-between">
                <span className="text-muted-foreground">GST (18%)</span>
                <span className="font-mono">₹{currentInternalQuote.tax.toLocaleString()}</span>
              </div>
              <div className="flex justify-between text-success">
                <span>Margin</span>
                <span className="font-mono">
                  ₹{currentInternalQuote.margin.toLocaleString()} (
                  {currentInternalQuote.marginPercent.toFixed(0)}%)
                </span>
              </div>
            </div>

            <div className="pt-4 border-t border-border">
              <div className="flex justify-between items-center">
                <span className="font-semibold text-foreground">Total</span>
                <span className="font-mono font-bold text-2xl text-foreground">
                  ₹{currentInternalQuote.total.toLocaleString()}
                </span>
              </div>
            </div>

            <div className="space-y-2 pt-4">
              <button onClick={handleCalculate} disabled={isCalculating} className="w-full btn-primary">
                {isCalculating ? (
                  <Loader2 className="h-4 w-4 animate-spin mx-auto" />
                ) : (
                  <>
                    <DollarSign className="h-4 w-4 mr-2" />
                    Calculate & Save
                  </>
                )}
              </button>
              <button onClick={handleSaveDraft} className="w-full btn-secondary">
                <Save className="h-4 w-4" />
                Save as Draft
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
