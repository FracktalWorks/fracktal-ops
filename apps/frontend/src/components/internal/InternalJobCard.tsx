import { useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import type { InternalQuoteItem, InternalJobItemConfig } from '@/types/internal';
import type { MachineOption, ProcessOption } from '@/types/internal';
import type { MaterialOption, InfillOption, PrecisionOption } from '@/types/customer';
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
  Eye,
  XCircle,
} from 'lucide-react';
import { ModelThumbnail } from '@/components/parts/ModelThumbnail';
import { ModelViewer } from '@/components/quote/ModelViewer';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { getCleanModelUrl } from '@/lib/blobRegistry';
import { LARGE_FILE_PREVIEW_BYTES, formatMegabytes } from '@/lib/uploadLimits';
import { previewBlocked, useUploadConfigState } from '@/hooks/useUploadConfig';
import { storedUrlOf } from '@/lib/storedUpload';

interface InternalJobCardProps {
  item: InternalQuoteItem;
  machines: MachineOption[];
  processes: ProcessOption[];
  materials?: MaterialOption[];
  infillOptions?: InfillOption[];
  precisionOptions?: PrecisionOption[];
  onRemove: () => void;
  onUpdateConfig: (config: Partial<InternalJobItemConfig>) => void;
  onAnalyze?: () => Promise<void>;
  /** Staff set this part's unit price by hand. */
  onOverridePrice?: (unitPrice: number) => void;
  onToggleCannotPrint?: (cannotPrint: boolean) => void;
  isDuplicate?: boolean;
  duplicateOf?: string;
}

export function InternalJobCard({
  item,
  machines,
  processes,
  materials = [],
  infillOptions = [],
  precisionOptions = [],
  onRemove,
  onUpdateConfig,
  onAnalyze,
  onOverridePrice,
  onToggleCannotPrint,
  isDuplicate = false,
  duplicateOf,
}: InternalJobCardProps) {
  const [isExpanded, setIsExpanded] = useState(false);
  const unitPrice = item.pricing.calculatedPrice || 0;
  // To the paisa ("2341.10", not "2341.1"); parses back to the same number,
  // so leaving the box without a change doesn't make it a hand price.
  const shownPrice = unitPrice > 0 ? unitPrice.toFixed(2) : '';
  const [priceDraft, setPriceDraft] = useState<string>(shownPrice);
  useEffect(() => { setPriceDraft(shownPrice); }, [shownPrice]);
  const commitPrice = () => {
    const value = parseFloat(priceDraft);
    if (!Number.isNaN(value) && value > 0 && value !== unitPrice) onOverridePrice?.(value);
  };
  const [showPricingDebug, setShowPricingDebug] = useState(false);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [is3DModalOpen, setIs3DModalOpen] = useState(false);

  // A very large file (direct upload) is never loaded into the browser's
  // thumbnail or 3D viewer: no preview link at all.
  const { config: uploadConfig, loaded: uploadConfigLoaded } = useUploadConfigState();
  const tooLargeForPreview = previewBlocked({
    sizeBytes: item.file.size ?? 0,
    storedUrl: Boolean(storedUrlOf(item.file.url)),
    config: uploadConfig,
    configLoaded: uploadConfigLoaded,
    previewLimitBytes: LARGE_FILE_PREVIEW_BYTES,
  });
  const modelUrl = item.file.url && !tooLargeForPreview ? (getCleanModelUrl(item.file.url) || item.file.url) : undefined;
  const volumeCm3 = item.file.volumeMm3 / 1000;
  const selectedMachine = machines.find((m) => m.id === item.config.machineId);
  const selectedMaterial = materials.find((m) => m.id === item.config.materialId);
  const activeProcesses = processes.filter((p) => p.isActive !== false || p.id === item.config.processId);
  const availableColors = selectedMaterial?.colors?.length ? selectedMaterial.colors : [];
  const hasCurrentInfill = infillOptions.some((o) => o.percent === item.config.infillPercent);
  const controlsDisabled = Boolean(item.cannotPrint);

  return (
    <div
      className={cn(
        'card-industrial overflow-hidden transition-all',
        isDuplicate && 'border-amber-500/50',
        item.cannotPrint && 'opacity-60 bg-muted/20 border-destructive/40 grayscale-[25%]'
      )}
    >
      {/* Cannot print warning banner */}
      {item.cannotPrint && (
        <div className="px-4 py-2 bg-destructive/10 border-b border-destructive/20 flex items-center justify-between text-destructive text-xs" data-testid={`cannot-print-banner-${item.id}`}>
          <div className="flex items-center gap-1.5 font-medium">
            <XCircle className="h-3.5 w-3.5 shrink-0" />
            <span>Cannot be printed: {item.cannotPrintReason || 'Excluded from quote'}</span>
          </div>
          <span className="font-mono text-muted-foreground font-semibold shrink-0">₹0.00 (Excluded)</span>
        </div>
      )}

      {/* Duplicate warning */}
      {isDuplicate && (
        <div className="px-4 py-2 bg-amber-500/10 border-b border-amber-500/20 flex items-center gap-2 text-amber-700 dark:text-amber-400 text-xs">
          <AlertTriangle className="h-3 w-3" />
          <span>Possible duplicate of {duplicateOf}</span>
        </div>
      )}

      {/* Main content */}
      <div className="p-4">
        <div className="flex items-start gap-4">
          {/* Thumbnail (clickable to open 3D preview) */}
          <div
            onClick={() => modelUrl && setIs3DModalOpen(true)}
            title={modelUrl ? 'Click to view 3D model' : undefined}
            className={cn(
              'h-16 w-16 rounded-xl bg-card border border-border overflow-hidden flex items-center justify-center shrink-0 shadow-sm relative group',
              modelUrl && 'cursor-pointer hover:ring-2 hover:ring-primary/50 transition-all'
            )}
          >
            {modelUrl ? (
              <>
                <ModelThumbnail modelUrl={modelUrl} className="h-full w-full object-cover" />
                <div className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 flex items-center justify-center transition-opacity rounded-xl">
                  <Eye className="h-5 w-5 text-white drop-shadow-md" />
                </div>
              </>
            ) : (
              <Package className="h-7 w-7 text-muted-foreground/50" />
            )}
          </div>

          {/* Info */}
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => modelUrl && setIs3DModalOpen(true)}
                className="font-mono text-sm font-medium text-foreground hover:text-primary transition-colors truncate text-left"
                title={modelUrl ? 'Click to preview 3D model' : undefined}
              >
                {item.file.name}
              </button>
              {modelUrl && (
                <button
                  type="button"
                  onClick={() => setIs3DModalOpen(true)}
                  className="p-1 rounded hover:bg-muted text-muted-foreground hover:text-primary transition-colors shrink-0"
                  title="View 3D Model"
                >
                  <Eye className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
            <div className="flex items-center gap-3 mt-1 text-xs text-muted-foreground">
              {/* No volume means the part was never measured (it couldn't be
                  sliced): its size here was a 10 × 10 × 10 mm placeholder. */}
              {tooLargeForPreview && (uploadConfigLoaded || item.file.size > 0) && (
                <span data-testid="large-file-note">
                  {item.file.size > 0 ? `${formatMegabytes(item.file.size)} · Large file: preview not shown` : 'Preview not shown: file size unknown'}
                </span>
              )}
              {item.file.volumeMm3 > 0 ? (
                <>
                  <span className="flex items-center gap-1">
                    <Ruler className="h-3 w-3" />
                    {volumeCm3.toFixed(1)} cm³
                  </span>
                  <span>
                    {item.file.boundingBox.map((d) => d.toFixed(0)).join(' × ')} mm
                  </span>
                </>
              ) : (
                <span data-testid="size-not-measured">Size not measured</span>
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
                  if (item.cannotPrint) return;
                  setIsAnalyzing(true);
                  try {
                    await onAnalyze();
                  } finally {
                    setIsAnalyzing(false);
                  }
                }}
                disabled={isAnalyzing || Boolean(item.cannotPrint)}
                title={item.cannotPrint ? 'Part cannot be printed' : undefined}
                className={cn(
                  "btn-primary py-1 px-3 text-xs rounded-lg whitespace-nowrap",
                  item.cannotPrint && "opacity-50 cursor-not-allowed"
                )}
              >
                {isAnalyzing ? (
                  <span className="flex items-center gap-2">
                    <Loader2 className="h-3 w-3 animate-spin" />
                    Slicing…
                  </span>
                ) : !!item.slicerOutput ? (
                  'Re-slice'
                ) : (
                  'Slice & price'
                )}
              </button>
            )}
          </div>
        </div>

        {/* Editable print configuration */}
        <div className="mt-4 pt-4 border-t border-border grid gap-3 grid-cols-2 sm:grid-cols-3 lg:grid-cols-6">
          <div>
            <label className="text-[11px] font-medium text-muted-foreground" htmlFor={`process-${item.id}`}>
              Process
            </label>
            <select
              id={`process-${item.id}`}
              value={item.config.processId || activeProcesses[0]?.id || ''}
              onChange={(e) => onUpdateConfig({ processId: e.target.value })}
              disabled={controlsDisabled}
              className="input-field mt-1 h-9 py-1 text-xs"
              aria-label={`Process for ${item.file.name}`}
            >
              {activeProcesses.map((proc) => (
                <option key={proc.id} value={proc.id}>
                  {proc.name}
                </option>
              ))}
              {activeProcesses.length === 0 && <option value="">FDM</option>}
            </select>
          </div>

          <div>
            <label className="text-[11px] font-medium text-muted-foreground" htmlFor={`material-${item.id}`}>
              Material
            </label>
            <select
              id={`material-${item.id}`}
              value={item.config.materialId || ''}
              onChange={(e) => {
                const nextMat = materials.find((m) => m.id === e.target.value);
                const nextColors = nextMat?.colors || [];
                const keepColor = nextColors.length === 0 || nextColors.includes(item.config.color);
                onUpdateConfig({
                  materialId: e.target.value,
                  ...(keepColor ? {} : { color: nextColors[0] }),
                });
              }}
              disabled={controlsDisabled || materials.length === 0}
              className="input-field mt-1 h-9 py-1 text-xs"
              aria-label={`Material for ${item.file.name}`}
            >
              {materials.map((mat) => (
                <option key={mat.id} value={mat.id}>
                  {mat.name}
                </option>
              ))}
              {materials.length === 0 && <option value="">Loading...</option>}
            </select>
          </div>

          <div>
            <label className="text-[11px] font-medium text-muted-foreground" htmlFor={`color-${item.id}`}>
              Color
            </label>
            {availableColors.length > 0 ? (
              <select
                id={`color-${item.id}`}
                value={availableColors.includes(item.config.color) ? item.config.color : availableColors[0]}
                onChange={(e) => onUpdateConfig({ color: e.target.value })}
                disabled={controlsDisabled}
                className="input-field mt-1 h-9 py-1 text-xs"
                aria-label={`Color for ${item.file.name}`}
              >
                {availableColors.map((color) => (
                  <option key={color} value={color}>
                    {color}
                  </option>
                ))}
              </select>
            ) : (
              <input
                id={`color-${item.id}`}
                type="text"
                value={item.config.color || ''}
                onChange={(e) => onUpdateConfig({ color: e.target.value })}
                disabled={controlsDisabled}
                className="input-field mt-1 h-9 py-1 text-xs"
                placeholder="White"
                aria-label={`Color for ${item.file.name}`}
              />
            )}
          </div>

          <div>
            <label className="text-[11px] font-medium text-muted-foreground" htmlFor={`resolution-${item.id}`}>
              Resolution
            </label>
            <select
              id={`resolution-${item.id}`}
              value={item.config.precisionId || precisionOptions[0]?.id || ''}
              onChange={(e) => onUpdateConfig({ precisionId: e.target.value })}
              disabled={controlsDisabled || precisionOptions.length === 0}
              className="input-field mt-1 h-9 py-1 text-xs"
              aria-label={`Resolution for ${item.file.name}`}
            >
              {precisionOptions.map((prec) => (
                <option key={prec.id} value={prec.id}>
                  {prec.name} ({prec.layerHeight} mm)
                </option>
              ))}
              {precisionOptions.length === 0 && <option value="">Standard</option>}
            </select>
          </div>

          <div>
            <label className="text-[11px] font-medium text-muted-foreground" htmlFor={`density-${item.id}`}>
              Density
            </label>
            <select
              id={`density-${item.id}`}
              value={String(item.config.infillPercent)}
              onChange={(e) => onUpdateConfig({ infillPercent: Number(e.target.value) })}
              disabled={controlsDisabled}
              className="input-field mt-1 h-9 py-1 text-xs"
              aria-label={`Density for ${item.file.name}`}
            >
              {!hasCurrentInfill && (
                <option value={String(item.config.infillPercent)}>
                  {item.config.infillPercent}%
                </option>
              )}
              {infillOptions.map((opt) => (
                <option key={opt.id} value={String(opt.percent)}>
                  {opt.percent}%{opt.name ? ` · ${opt.name}` : ''}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="text-[11px] font-medium text-muted-foreground" htmlFor={`quantity-${item.id}`}>
              Quantity
            </label>
            <input
              id={`quantity-${item.id}`}
              type="number"
              min={1}
              step={1}
              inputMode="numeric"
              value={item.config.quantity}
              onChange={(e) => {
                const parsed = parseInt(e.target.value, 10);
                if (!Number.isNaN(parsed) && parsed >= 1) {
                  onUpdateConfig({ quantity: parsed });
                }
              }}
              disabled={controlsDisabled}
              className="input-field mt-1 h-9 py-1 text-xs font-mono"
              aria-label={`Quantity for ${item.file.name}`}
            />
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
            {onToggleCannotPrint && (
              <button
                type="button"
                onClick={() => onToggleCannotPrint(!item.cannotPrint)}
                className={cn(
                  "btn-secondary text-xs px-2.5 flex items-center gap-1 transition-colors",
                  item.cannotPrint
                    ? "bg-destructive/15 text-destructive border-destructive/30 font-semibold hover:bg-destructive/25"
                    : "hover:text-destructive hover:border-destructive/30"
                )}
                title={item.cannotPrint ? "Mark part as printable" : "Mark part as cannot be printed"}
                data-testid={`cannot-print-toggle-${item.id}`}
              >
                <XCircle className="h-3 w-3" />
                {item.cannotPrint ? "Cannot Print ✓" : "Cannot Print"}
              </button>
            )}
            <button
              onClick={() => setShowPricingDebug(!showPricingDebug)}
              className="btn-secondary text-xs px-2"
            >
              <IndianRupee className="h-3 w-3" />
            </button>
            <button onClick={onRemove} className="btn-secondary text-xs px-2 text-destructive"
              title={`Remove ${item.file.name}`} aria-label={`Remove ${item.file.name}`}>
              <Trash2 className="h-3 w-3" />
            </button>
          </div>
        </div>

        {/* Price: automatic, or entered by staff (a part that couldn't be
            priced automatically must get one before the quote is sent). */}
        <div className="mt-3 pt-3 border-t border-border space-y-1.5" data-testid={`part-price-${item.id}`}>
          {item.pricingError && !item.cannotPrint && (
            <p className="text-xs text-amber-700 dark:text-amber-400">
              Couldn't be priced automatically: {item.pricingError}. Enter a price.
            </p>
          )}
          <div className="flex items-center justify-between gap-3 text-sm">
            <label className="flex items-center gap-2 text-muted-foreground" htmlFor={`unit-price-${item.id}`}>
              Unit price ₹
              <input
                id={`unit-price-${item.id}`}
                type="number"
                min="0"
                step="0.01"
                inputMode="decimal"
                value={item.cannotPrint ? '0.00' : priceDraft}
                onChange={(e) => setPriceDraft(e.target.value)}
                onBlur={commitPrice}
                onKeyDown={(e) => { if (e.key === 'Enter') commitPrice(); }}
                disabled={!onOverridePrice || Boolean(item.cannotPrint)}
                className={cn(
                  "input-field w-28 py-1 font-mono text-sm",
                  item.cannotPrint && "opacity-50 cursor-not-allowed bg-muted/50"
                )}
                aria-label={`Unit price for ${item.file.name}`}
              />
            </label>
            <span className="font-mono font-semibold text-foreground">
              {item.cannotPrint ? (
                <span className="text-destructive font-mono font-semibold text-xs bg-destructive/10 px-2 py-1 rounded border border-destructive/20" data-testid={`cannot-print-price-${item.id}`}>
                  Cannot Print · ₹0.00 (Excluded)
                </span>
              ) : unitPrice > 0 ? (
                `× ${item.config.quantity || 1} = ₹${(item.pricing.finalPrice || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
              ) : (
                <span className="text-amber-700 dark:text-amber-400 text-xs font-sans font-medium">Needs a price</span>
              )}
            </span>
          </div>
        </div>

        {/* Slicer output summary — shown after a real slice, never for estimates */}
        {item.slicerOutput && !item.slicerOutput.estimate && (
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
            <label htmlFor={`machine-${item.id}`} className="text-xs font-medium text-foreground">Machine</label>
            <select
              id={`machine-${item.id}`}
              name="machineId"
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
              <label htmlFor={`supports-${item.id}`} className="text-xs font-medium text-foreground">Supports</label>
              <select
                id={`supports-${item.id}`}
                name="supportMode"
                value={item.config.supportMode ?? (item.config.supportType === 'none' ? 'off' : 'auto')}
                onChange={(e) => {
                  const mode = e.target.value as 'auto' | 'off';
                  // Tree supports come from the machine record (Fracktory's own).
                  onUpdateConfig({ supportMode: mode, supportType: mode === 'off' ? 'none' : 'tree' });
                }}
                className="input-field mt-1 text-sm"
              >
                <option value="auto">Automatic (where overhangs need them)</option>
                <option value="off">Off (print without supports)</option>
              </select>
              <p className="mt-1 text-[10px] text-muted-foreground">
                {item.pricing?.supportsRequired === false
                  ? 'This part needs no supports.'
                  : item.pricing?.supportGrams
                    ? `Supports: ${item.pricing.supportGrams.toFixed(1)} g, ${Math.round((item.pricing.supportTimeSeconds ?? 0) / 60)} min`
                    : 'Re-price to see what supports add.'}
              </p>
            </div>
            {/* Support Density removed, we use the Slicer API's supportVolumeMm3 */}
          </div>

          {/* Internal notes */}
          <div>
            <label htmlFor={`part-notes-${item.id}`} className="text-xs font-medium text-foreground">Internal Notes</label>
            <textarea
              id={`part-notes-${item.id}`}
              name="partInternalNotes"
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
            {item.slicerOutput && !item.slicerOutput.estimate && (
              <div>
                <p className="text-xs text-slate-500 mb-2">Slice results</p>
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
                  <span className="text-slate-500">machine time</span>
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

      {is3DModalOpen && modelUrl && (
        <Dialog open={is3DModalOpen} onOpenChange={setIs3DModalOpen}>
          <DialogContent className="max-w-4xl bg-card border-border text-foreground p-0 overflow-hidden rounded-2xl shadow-elevated">
            <div className="flex flex-col h-[650px]">
              <div className="flex items-center justify-between p-4 border-b border-border bg-muted/40 pr-12">
                <div className="flex items-center gap-2 min-w-0">
                  <Package className="h-5 w-5 text-primary shrink-0" />
                  <h3 className="font-semibold text-foreground text-sm font-mono truncate">{item.file.name}</h3>
                </div>
              </div>
              <div className="flex-1 relative bg-secondary/10">
                <ModelViewer
                  className="w-full h-full"
                  fileUrl={modelUrl}
                  onClose={() => setIs3DModalOpen(false)}
                />
              </div>
            </div>
          </DialogContent>
        </Dialog>
      )}
    </div>
  );
}
