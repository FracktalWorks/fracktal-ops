import { useState } from 'react';
import { cn } from '@/lib/utils';
import type { InternalQuoteItem, InternalJobItemConfig } from '@/types/internal';
import type { MachineOption, ProcessOption } from '@/types/internal';
import {
  Package,
  Settings2,
  Trash2,
  ChevronDown,
  ChevronUp,
  Clock,
  Layers,
  IndianRupee,
  Ruler,
  Edit3,
  AlertTriangle,
  Loader2,
} from 'lucide-react';
import { ModelThumbnail } from '@/components/parts/ModelThumbnail';
import { getCleanModelUrl } from '@/lib/blobRegistry';

interface InternalJobCardProps {
  item: InternalQuoteItem;
  machines: MachineOption[];
  processes: ProcessOption[];
  onRemove: () => void;
  onUpdateConfig: (config: Partial<InternalJobItemConfig>) => void;
  onAnalyze?: () => Promise<void>;
  isDuplicate?: boolean;
  duplicateOf?: string;
}

export function InternalJobCard({
  item,
  machines,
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
  const selectedMachine = machines.find((m) => m.id === item.config.machineId);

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
          {(() => {
            const rawUrl = item.config.fileUrl || item.file.url;
            const modelUrl = rawUrl ? (getCleanModelUrl(rawUrl) || rawUrl) : undefined;
            return (
              <div className="h-16 w-16 rounded-xl bg-card border border-border overflow-hidden flex items-center justify-center shrink-0 shadow-sm">
                {modelUrl ? (
                  <ModelThumbnail modelUrl={modelUrl} className="h-full w-full object-cover" />
                ) : (
                  <Package className="h-7 w-7 text-muted-foreground/50" />
                )}
              </div>
            );
          })()}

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
              {selectedMachine && (
                <span className="px-2 py-0.5 rounded bg-primary/10 text-xs text-primary">
                  {selectedMachine.name}
                </span>
              )}
            </div>
          </div>

          {/* Analyze button — always visible */}
          <div className="text-right shrink-0">
            {onAnalyze && (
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
                className="btn-primary py-1 px-3 text-xs rounded-lg whitespace-nowrap"
              >
                {isAnalyzing ? (
                  <span className="flex items-center gap-2">
                    <Loader2 className="h-3 w-3 animate-spin" />
                    Analyzing…
                  </span>
                ) : !!item.slicerOutput ? (
                  'Analyze'
                ) : (
                  'Analyze'
                )}
              </button>
            )}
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
              <IndianRupee className="h-3 w-3" />
            </button>
            <button onClick={onRemove} className="btn-secondary text-xs px-2 text-destructive">
              <Trash2 className="h-3 w-3" />
            </button>
          </div>
        </div>

        {/* Slicer output summary — shown after analysis */}
        {item.slicerOutput && (
          <div className="mt-3 pt-3 border-t border-border grid grid-cols-3 gap-2 text-xs">
            <div className="flex flex-col items-center bg-muted/40 rounded px-2 py-1.5">
              <span className="text-muted-foreground flex items-center gap-1 mb-0.5">
                <Layers className="h-3 w-3" /> Mass
              </span>
              <span className="font-mono text-foreground font-medium">
                {item.slicerOutput.filamentGrams.toFixed(1)} g
              </span>
            </div>
            <div className="flex flex-col items-center bg-muted/40 rounded px-2 py-1.5">
              <span className="text-muted-foreground flex items-center gap-1 mb-0.5">
                <Ruler className="h-3 w-3" /> Layers
              </span>
              <span className="font-mono text-foreground font-medium">
                {item.slicerOutput.layers}
              </span>
            </div>
            <div className="flex flex-col items-center bg-muted/40 rounded px-2 py-1.5">
              <span className="text-muted-foreground flex items-center gap-1 mb-0.5">
                <Clock className="h-3 w-3" /> Support
              </span>
              <span className="font-mono text-foreground font-medium">
                {((item.slicerOutput.supportVolumeMm3 ?? 0) * 0.00124).toFixed(2)} g
              </span>
            </div>
          </div>
        )}

      </div>

      {/* Expanded config */}
      {isExpanded && (
        <div className="p-4 bg-muted/30 border-t border-border space-y-4">
          {/* Machine selection */}
          <div>
            <label className="text-xs font-medium text-foreground">Machine</label>
            <select
              value={item.config.machineId || ''}
              onChange={(e) => onUpdateConfig({ machineId: e.target.value })}
              className="input-field mt-1 text-sm"
            >
              <option value="">Auto-assign</option>
              {machines.map((machine) => (
                <option key={machine.id} value={machine.id} disabled={!machine.isAvailable}>
                  {machine.name} {!machine.isAvailable && '(Unavailable)'}
                </option>
              ))}
            </select>
            {/* Staff-only — the backend resolves and returns this on every
                Calculate/Recalculate whenever "Auto-assign" is selected
                (build-volume fit + material temperature compatibility);
                never shown to a customer at all (pricing.py never sends
                resolvedMachine to a non-staff caller in the first place). */}
            {!item.config.machineId && item.pricing?.resolvedMachine?.name && (
              <p className="mt-1 text-[11px] text-muted-foreground">
                Auto-assigned: <span className="font-medium text-foreground">{item.pricing.resolvedMachine.name}</span>
              </p>
            )}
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
            {/* Support Density removed, we use the Slicer API's supportVolumeMm3 */}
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
                    <span className="text-cyan-400">{item.slicerOutput.filamentGrams.toFixed(1)}g</span>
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
                    ₹{item.pricing.breakdown.material_cost}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">machine_time</span>
                  <span className="text-emerald-400">
                    ₹{item.pricing.breakdown.machineTime_price}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">support</span>
                  <span className="text-emerald-400">
                    ₹{item.pricing.breakdown.support_cost}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">post-processing</span>
                  <span className="text-emerald-400">
                    ₹{item.pricing.breakdown.post_processing_cost}
                  </span>
                </div>
                <div className="flex justify-between pt-1 border-t border-slate-700">
                  <span className="text-slate-400">margin</span>
                  <span className="text-yellow-400">
                    ₹{item.pricing.margin_price} ({item.pricing.marginPercent}%)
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
