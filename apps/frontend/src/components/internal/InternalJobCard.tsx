import { useState } from 'react';
import { cn } from '@/lib/utils';
import type { InternalQuoteItem, InternalJobItemConfig } from '@/types/internal';
import type { PrinterOption, ProcessOption } from '@/types/internal';
import {
  Package,
  Settings2,
  Trash2,
  ChevronDown,
  ChevronUp,
  Clock,
  Layers,
  DollarSign,
  Ruler,
  Edit3,
  AlertTriangle,
  Loader2,
} from 'lucide-react';

interface InternalJobCardProps {
  item: InternalQuoteItem;
  printers: PrinterOption[];
  processes: ProcessOption[];
  onRemove: () => void;
  onUpdateConfig: (config: Partial<InternalJobItemConfig>) => void;
  onAnalyze?: () => Promise<void>;
  isDuplicate?: boolean;
  duplicateOf?: string;
}

export function InternalJobCard({
  item,
  printers,
  processes,
  onRemove,
  onUpdateConfig,
  onAnalyze,
  isDuplicate = false,
  duplicateOf,
}: InternalJobCardProps) {
  const [isExpanded, setIsExpanded] = useState(false);
  const [showPricingDebug, setShowPricingDebug] = useState(false);
  const [isAnalyzing, setIsAnalyzing] = useState(false);

  const volumeCm3 = item.file.volumeMm3 / 1000;
  const selectedPrinter = printers.find((p) => p.id === item.config.printerId);

  return (
    <div
      className={cn(
        'card-industrial overflow-hidden',
        isDuplicate && 'border-amber-500/50'
      )}
    >
      {/* Duplicate warning */}
      {isDuplicate && (
        <div className="px-4 py-2 bg-amber-500/10 border-b border-amber-500/20 flex items-center gap-2 text-amber-500 text-xs">
          <AlertTriangle className="h-3 w-3" />
          <span>Possible duplicate of {duplicateOf}</span>
        </div>
      )}

      {/* Main content */}
      <div className="p-4">
        <div className="flex items-start gap-4">
          {/* Thumbnail */}
          <div className="h-16 w-16 rounded-lg bg-gradient-to-br from-muted to-muted/50 flex items-center justify-center shrink-0">
            <Package className="h-7 w-7 text-muted-foreground/50" />
          </div>

          {/* Info */}
          <div className="flex-1 min-w-0">
            <p className="font-mono text-sm font-medium text-foreground truncate">
              {item.file.name}
            </p>
            <div className="flex items-center gap-3 mt-1 text-xs text-muted-foreground">
              <span className="flex items-center gap-1">
                <Ruler className="h-3 w-3" />
                {volumeCm3.toFixed(1)} cm³
              </span>
              <span>
                {item.file.boundingBox.map((d) => d.toFixed(0)).join(' × ')} mm
              </span>
              {onAnalyze && volumeCm3 === 0 && (
                <button
                  onClick={async () => {
                    setIsAnalyzing(true);
                    try {
                      await onAnalyze();
                    } finally {
                      setIsAnalyzing(false);
                    }
                  }}
                  disabled={isAnalyzing}
                  className="ml-2 btn-secondary py-0.5 px-2 text-[10px] h-auto rounded-full bg-primary/10 text-primary hover:bg-primary/20 border-primary/20"
                >
                  {isAnalyzing ? (
                    <span className="flex items-center gap-1"><Loader2 className="h-3 w-3 animate-spin" /> Analyzing...</span>
                  ) : (
                    'Analyze'
                  )}
                </button>
              )}
            </div>

            {/* Quick config */}
            <div className="flex flex-wrap gap-1.5 mt-2">
              <span className="px-2 py-0.5 rounded bg-muted text-xs text-muted-foreground">
                {item.config.color}
              </span>
              <span className="px-2 py-0.5 rounded bg-muted text-xs text-muted-foreground">
                {item.config.infillPercent}% infill
              </span>
              <span className="px-2 py-0.5 rounded bg-muted text-xs text-muted-foreground">
                Qty: {item.config.quantity}
              </span>
              {selectedPrinter && (
                <span className="px-2 py-0.5 rounded bg-primary/10 text-xs text-primary">
                  {selectedPrinter.name}
                </span>
              )}
            </div>
          </div>

          {/* Price */}
          <div className="text-right">
            <p className="font-mono font-bold text-lg text-foreground">
              ₹{item.pricing.finalPrice.toLocaleString()}
            </p>
            {item.pricing.overridePrice && (
              <p className="text-xs text-muted-foreground line-through">
                ₹{item.pricing.calculatedPrice.toLocaleString()}
              </p>
            )}
            <p className="text-xs text-success">
              +₹{item.pricing.margin.toLocaleString()} margin
            </p>
          </div>
        </div>

        {/* Actions */}
        <div className="flex items-center justify-between mt-4 pt-4 border-t border-border">
          <button
            onClick={() => setIsExpanded(!isExpanded)}
            className="text-xs text-muted-foreground hover:text-foreground flex items-center gap-1"
          >
            {isExpanded ? (
              <>
                <ChevronUp className="h-3 w-3" />
                Hide Details
              </>
            ) : (
              <>
                <ChevronDown className="h-3 w-3" />
                Show Details
              </>
            )}
          </button>

          <div className="flex gap-2">
            <button
              onClick={() => setShowPricingDebug(!showPricingDebug)}
              className="btn-secondary text-xs px-2"
            >
              <DollarSign className="h-3 w-3" />
            </button>
            <button onClick={onRemove} className="btn-secondary text-xs px-2 text-destructive">
              <Trash2 className="h-3 w-3" />
            </button>
          </div>
        </div>
      </div>

      {/* Expanded config */}
      {isExpanded && (
        <div className="p-4 bg-muted/30 border-t border-border space-y-4">
          {/* Printer selection */}
          <div>
            <label className="text-xs font-medium text-foreground">Printer</label>
            <select
              value={item.config.printerId || ''}
              onChange={(e) => onUpdateConfig({ printerId: e.target.value })}
              className="input-field mt-1 text-sm"
            >
              <option value="">Auto-assign</option>
              {printers.map((printer) => (
                <option key={printer.id} value={printer.id} disabled={!printer.isAvailable}>
                  {printer.name} {!printer.isAvailable && '(Unavailable)'}
                </option>
              ))}
            </select>
          </div>

          {/* Support settings */}
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="text-xs font-medium text-foreground">Support Type</label>
              <select
                value={item.config.supportType || 'normal'}
                onChange={(e) =>
                  onUpdateConfig({ supportType: e.target.value as any })
                }
                className="input-field mt-1 text-sm"
              >
                <option value="none">None</option>
                <option value="normal">Normal</option>
                <option value="tree">Tree</option>
                <option value="organic">Organic</option>
              </select>
            </div>
            <div>
              <label className="text-xs font-medium text-foreground">
                Support Density (%)
              </label>
              <input
                type="number"
                value={item.config.supportDensity || 15}
                onChange={(e) =>
                  onUpdateConfig({ supportDensity: parseInt(e.target.value) || 15 })
                }
                className="input-field mt-1 text-sm"
                min={5}
                max={50}
              />
            </div>
          </div>

          {/* Internal notes */}
          <div>
            <label className="text-xs font-medium text-foreground">Internal Notes</label>
            <textarea
              value={item.config.internalNotes || ''}
              onChange={(e) => onUpdateConfig({ internalNotes: e.target.value })}
              className="input-field mt-1 text-sm min-h-[60px] resize-none"
              placeholder="Notes for production..."
            />
          </div>
        </div>
      )}

      {/* Pricing debug panel */}
      {showPricingDebug && (
        <div className="p-4 bg-slate-900 border-t border-border">
          <p className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-3">
            Pricing Debug
          </p>
          <div className="grid gap-4 sm:grid-cols-2">
            {/* Slicer output */}
            {item.slicerOutput && (
              <div>
                <p className="text-xs text-slate-500 mb-2">Slicer Output</p>
                <div className="font-mono text-xs space-y-1">
                  <div className="flex justify-between">
                    <span className="text-slate-500">print_time</span>
                    <span className="text-cyan-400">
                      {(item.slicerOutput.printTimeSeconds / 3600).toFixed(1)} hrs
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">filament</span>
                    <span className="text-cyan-400">{item.slicerOutput.filamentGrams}g</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">layers</span>
                    <span className="text-cyan-400">{item.slicerOutput.layers}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">support_vol</span>
                    <span className="text-cyan-400">
                      {(item.slicerOutput.supportVolumeMm3 / 1000).toFixed(2)} cm³
                    </span>
                  </div>
                </div>
              </div>
            )}

            {/* Pricing breakdown */}
            <div>
              <p className="text-xs text-slate-500 mb-2">Cost Breakdown</p>
              <div className="font-mono text-xs space-y-1">
                <div className="flex justify-between">
                  <span className="text-slate-500">material</span>
                  <span className="text-emerald-400">
                    ₹{item.pricing.breakdown.materialCost}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">machine_time</span>
                  <span className="text-emerald-400">
                    ₹{item.pricing.breakdown.machineTimeCost}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">support</span>
                  <span className="text-emerald-400">
                    ₹{item.pricing.breakdown.supportCost}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">labor</span>
                  <span className="text-emerald-400">
                    ₹{item.pricing.breakdown.laborCost}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">overhead</span>
                  <span className="text-emerald-400">
                    ₹{item.pricing.breakdown.overheadCost}
                  </span>
                </div>
                <div className="flex justify-between pt-1 border-t border-slate-700">
                  <span className="text-slate-400">margin</span>
                  <span className="text-yellow-400">
                    ₹{item.pricing.margin} ({item.pricing.marginPercent}%)
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
