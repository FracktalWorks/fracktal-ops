import { useState } from 'react';
import { HelpCircle, Loader2, Package, Send, AlertTriangle } from 'lucide-react';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { cn } from '@/lib/utils';

export interface PartHelpDetails {
  id: string;
  fileName: string;
  processName?: string;
  materialName?: string;
  color?: string;
  infillPercent?: number;
  quantity?: number;
  boundingBox?: [number, number, number];
  volumeMm3?: number;
  totalPrice?: number;
  unitPrice?: number;
  dfmScore?: number;
  triangleCount?: number;
  isWatertight?: boolean;
  complexityReason?: string;
}

export interface GetHelpModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSubmit: (description: string) => Promise<void>;
  isLoading?: boolean;
  partDetails?: PartHelpDetails | null;
}

export function GetHelpModal({
  open,
  onOpenChange,
  onSubmit,
  isLoading = false,
  partDetails,
}: GetHelpModalProps) {
  const [description, setDescription] = useState('');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!description.trim()) return;
    await onSubmit(description);
    setDescription('');
    onOpenChange(false);
  };

  const volumeCm3 = partDetails?.volumeMm3 ? partDetails.volumeMm3 / 1000 : 0;
  const boundingBoxText = partDetails?.boundingBox
    ? `${partDetails.boundingBox[0].toFixed(1)} × ${partDetails.boundingBox[1].toFixed(1)} × ${partDetails.boundingBox[2].toFixed(1)} mm`
    : null;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="bg-card border-border text-foreground max-w-lg rounded-2xl shadow-elevated p-6">
        <DialogHeader className="space-y-2">
          <DialogTitle className="text-xl font-bold text-foreground tracking-tight flex items-center gap-2">
            <HelpCircle className="h-5 w-5 text-amber-700 dark:text-amber-400" />
            <span>Ask an engineer about this part</span>
          </DialogTitle>
          <DialogDescription className="text-muted-foreground text-xs">
            Review your selected STL configuration and describe what help or engineering review you need.
          </DialogDescription>
        </DialogHeader>

        {partDetails && (
          <div className="rounded-xl bg-secondary/50 border border-border p-4 space-y-3 mt-2 text-xs">
            <div className="flex items-center justify-between border-b border-border/50 pb-2">
              <div className="flex items-center gap-2 font-bold text-foreground truncate">
                <Package className="h-4 w-4 text-primary shrink-0" />
                <span className="truncate">{partDetails.fileName}</span>
              </div>
              {partDetails.quantity && (
                <span className="px-2 py-0.5 rounded-full bg-primary/10 text-primary font-mono text-[11px] font-semibold border border-primary/20 shrink-0">
                  ×{partDetails.quantity}
                </span>
              )}
            </div>

            <div className="grid grid-cols-2 gap-x-4 gap-y-2 text-muted-foreground">
              <div>
                <span className="block text-[10px] uppercase font-semibold text-muted-foreground/70">Process & Material</span>
                <span className="font-semibold text-foreground">
                  {partDetails.processName || 'FDM'} • {partDetails.materialName || 'PLA'}
                </span>
              </div>

              <div>
                <span className="block text-[10px] uppercase font-semibold text-muted-foreground/70">Color & Infill</span>
                <span className="font-semibold text-foreground">
                  {partDetails.color || 'White'} ({partDetails.infillPercent ?? 20}% Infill)
                </span>
              </div>

              {boundingBoxText && (
                <div>
                  <span className="block text-[10px] uppercase font-semibold text-muted-foreground/70">Dimensions</span>
                  <span className="font-mono text-foreground font-medium">{boundingBoxText}</span>
                </div>
              )}

              {volumeCm3 > 0 && (
                <div>
                  <span className="block text-[10px] uppercase font-semibold text-muted-foreground/70">Volume</span>
                  <span className="font-mono text-foreground font-medium">{volumeCm3.toFixed(2)} cm³</span>
                </div>
              )}

              {partDetails.dfmScore !== undefined && (
                <div>
                  <span className="block text-[10px] uppercase font-semibold text-muted-foreground/70">Printability score</span>
                  <span className={cn('font-mono font-bold', partDetails.dfmScore >= 80 ? 'text-emerald-700 dark:text-emerald-400' : partDetails.dfmScore >= 30 ? 'text-amber-700 dark:text-amber-400' : 'text-red-600 dark:text-red-400')}>
                    {partDetails.dfmScore}/100
                  </span>
                </div>
              )}

              {partDetails.totalPrice !== undefined && partDetails.totalPrice > 0 && (
                <div>
                  <span className="block text-[10px] uppercase font-semibold text-muted-foreground/70">Estimated Price</span>
                  <span className="font-mono font-bold text-foreground">₹{partDetails.totalPrice.toLocaleString('en-IN', { maximumFractionDigits: 2 })}</span>
                </div>
              )}
            </div>

            {partDetails.complexityReason === 'DFM_TRIANGLE_LIMIT' && (
              <div className="flex items-center gap-2 p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/20 text-amber-800 dark:text-amber-400 text-xs mt-2">
                <AlertTriangle className="h-4 w-4 shrink-0 text-amber-700 dark:text-amber-400" />
                <span>
                  High-complexity model {partDetails.triangleCount ? `(${partDetails.triangleCount.toLocaleString()} triangles)` : ''} requiring engineering review.
                </span>
              </div>
            )}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4 pt-2">
          <div>
            <label className="block text-xs font-semibold text-muted-foreground uppercase tracking-wider mb-1.5">
              Describe Your Requirements / Issues <span className="text-primary">*</span>
            </label>
            <textarea
              required
              rows={4}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="E.g., I need assistance optimizing orientation for thin walls, custom material suggestions, or tight tolerance requirements..."
              className="w-full px-3.5 py-2.5 bg-secondary/80 border border-border rounded-xl text-sm text-foreground placeholder:text-muted-foreground/50 focus:outline-none focus:ring-2 focus:ring-primary focus:border-transparent font-medium resize-none"
            />
          </div>

          <div className="flex items-center justify-end gap-3 pt-3 border-t border-border">
            <button
              type="button"
              onClick={() => onOpenChange(false)}
              className="px-4 py-2 text-xs font-semibold text-muted-foreground hover:text-foreground transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isLoading || !description.trim()}
              className="flex items-center gap-1.5 px-5 py-2.5 bg-amber-600 hover:bg-amber-500 text-white rounded-xl font-semibold text-xs transition-all shadow-sm disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {isLoading ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Submitting...
                </>
              ) : (
                <>
                  <Send className="h-3.5 w-3.5" />
                  Submit Request
                </>
              )}
            </button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
