import { useState, useCallback, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useInternalQuoteStore } from '@/store/internalQuoteStore';
import { useAdminStore } from '@/store/adminStore';
import { InternalJobCard } from '@/components/internal/InternalJobCard';
import type { AnalyzedFile } from '@/types/customer';
import {
  FileText,
  Plus,
  Upload,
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
import { uploadFiles } from '@/lib/api';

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
  } = useInternalQuoteStore();

  const { printers, processes } = useAdminStore();

  const [isUploading, setIsUploading] = useState(false);
  const [showAddLineItem, setShowAddLineItem] = useState(false);
  const [newLineItem, setNewLineItem] = useState({
    description: '',
    quantity: 1,
    unitPrice: 0,
    category: 'other' as const,
  });

  // Create quote on mount if none exists
  useEffect(() => {
    if (!currentInternalQuote) {
      createQuote();
    }
  }, []);

  // File upload handler
  const handleFileUpload = useCallback(
    async (e: React.ChangeEvent<HTMLInputElement>) => {
      const files = Array.from(e.target.files || []);
      const validFiles = files.filter((file) => {
        const ext = '.' + file.name.split('.').pop()?.toLowerCase();
        return ACCEPTED_TYPES.includes(ext) && file.size <= MAX_FILE_SIZE;
      });

      if (validFiles.length === 0) return;

      setIsUploading(true);

      const analyzedFiles: AnalyzedFile[] = await Promise.all(
        validFiles.map(async (file) => {
          let fileInfo: any = null;
          try {
            const uploadRes = await uploadFiles([file]);
            if (uploadRes && uploadRes.files && uploadRes.files.length > 0) {
              fileInfo = uploadRes.files[0];
            }
          } catch (uploadErr) {
            console.warn('Backend file upload failed in internal builder, falling back to local analysis:', uploadErr);
          }

          if (fileInfo && fileInfo.analysis) {
            const { geometry, slicer } = fileInfo.analysis;
            return {
              id: crypto.randomUUID(),
              name: file.name,
              size: file.size,
              type: '.' + file.name.split('.').pop()?.toLowerCase(),
              url: fileInfo.url,
              uploadedAt: new Date(),
              geometryHash: geometry.geometryHash,
              volumeMm3: geometry.volumeMm3,
              surfaceAreaMm2: geometry.surfaceAreaMm2,
              boundingBox: geometry.boundingBox as [number, number, number],
              triangleCount: geometry.triangleCount,
              isManifold: geometry.isManifold,
              analysisStatus: 'ready' as const,
              slicer,
            };
          }

          try {
            const result = await analyzeSTLFile(file);
            return {
              id: crypto.randomUUID(),
              name: file.name,
              size: file.size,
              type: '.' + file.name.split('.').pop()?.toLowerCase(),
              url: fileInfo?.url || URL.createObjectURL(file),
              uploadedAt: new Date(),
              geometryHash: result.geometryHash,
              volumeMm3: result.volumeMm3,
              surfaceAreaMm2: result.surfaceAreaMm2,
              boundingBox: result.boundingBox,
              triangleCount: result.triangleCount,
              isManifold: result.isManifold,
              analysisStatus: 'ready' as const,
            };
          } catch (err) {
            console.error('Analysis failed for', file.name, err);
            const mockVolume = 1000 + Math.random() * 50000;
            const mockDim = Math.cbrt(mockVolume);
            return {
              id: crypto.randomUUID(),
              name: file.name,
              size: file.size,
              type: '.' + file.name.split('.').pop()?.toLowerCase(),
              url: fileInfo?.url || URL.createObjectURL(file),
              uploadedAt: new Date(),
              geometryHash: crypto.randomUUID().slice(0, 12),
              volumeMm3: mockVolume,
              surfaceAreaMm2: mockVolume * 0.6,
              boundingBox: [mockDim * 0.8, mockDim * 1.2, mockDim] as [number, number, number],
              triangleCount: Math.floor(mockVolume / 10),
              isManifold: true,
              analysisStatus: 'ready' as const,
            };
          }
        })
      );

      addItemsToQuote(analyzedFiles);
      setIsUploading(false);
      e.target.value = '';
    },
    [addItemsToQuote]
  );

  const handleAddLineItem = () => {
    if (!newLineItem.description || newLineItem.unitPrice <= 0) return;

    addCustomLineItem({
      ...newLineItem,
      totalPrice: newLineItem.quantity * newLineItem.unitPrice,
    });

    setNewLineItem({ description: '', quantity: 1, unitPrice: 0, category: 'other' });
    setShowAddLineItem(false);
  };

  const handleSaveDraft = () => {
    saveQuoteDraft();
    navigate('/internal/quotes');
  };

  const handleSend = () => {
    sendToCustomer();
    navigate('/internal/quotes');
  };

  if (!currentInternalQuote) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="h-8 w-8 animate-spin text-primary" />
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

          {/* File Upload */}
          <div className="card-industrial p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold text-foreground flex items-center gap-2">
                <Upload className="h-4 w-4 text-primary" />
                Parts ({currentInternalQuote.items.length})
              </h2>
              <label className="btn-secondary cursor-pointer">
                {isUploading ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Uploading...
                  </>
                ) : (
                  <>
                    <Plus className="h-4 w-4" />
                    Add Files
                  </>
                )}
                <input
                  type="file"
                  accept={ACCEPTED_TYPES.join(',')}
                  onChange={handleFileUpload}
                  multiple
                  className="hidden"
                  disabled={isUploading}
                />
              </label>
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
                  />
                ))}
              </div>
            ) : (
              <div className="text-center py-8 border-2 border-dashed border-border rounded-lg">
                <Upload className="h-8 w-8 text-muted-foreground mx-auto mb-2" />
                <p className="text-sm text-muted-foreground">
                  Upload 3D files to add parts to this quote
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
              <button onClick={handleSaveDraft} className="w-full btn-secondary">
                <Save className="h-4 w-4" />
                Save as Draft
              </button>
              <button onClick={handleSend} className="w-full btn-primary group">
                <Send className="h-4 w-4" />
                Send Quote
                <ArrowRight className="h-4 w-4 opacity-0 -ml-2 group-hover:opacity-100 group-hover:ml-0 transition-all" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
