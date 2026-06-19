import { useRef, useState } from 'react';
import { X, Loader2, ShoppingCart, Clock, Layers, Scale, Ruler, Sparkles, AlertCircle, Calculator, RefreshCw, ChevronLeft, ChevronRight, HelpCircle } from 'lucide-react';
import type { SlicerData } from '@/types/customer';
import { ModelViewer } from '@/components/quote/ModelViewer';
import { cn } from '@/lib/utils';
import { ModelThumbnail } from './ModelThumbnail';
import { useAnimatedNumber } from '@/hooks/useAnimatedNumber';
import { analyzeFile as slicerAnalyze } from '@/lib/api';
import type { PricingBreakdown, SlicerAnalysisResult } from '@/types';
import {
  APPLICATION_CATEGORIES,
  type ApplicationCategory,
  type SubApplication,
  type ProcessKey,
  PROCESS_LABELS,
  FDM_KEYS,
  getRecommendedProcesses,
} from '@/lib/applicationMapping';

/** Maps precision name → pricing-engine precisionId */
const PRECISION_ID_MAP: Record<string, string> = {
  '1': 'draft',
  '2': 'standard',
  '3': 'high',
};

export interface InlinePartCardProps {
  id: string;
  name: string;
  thumbnailUrl?: string;
  rawFile?: File;
  status: 'analyzing' | 'ready' | 'error';
  boundingBox?: [number, number, number];
  volumeMm3?: number;
  isManifold?: boolean;
  slicer?: SlicerData;

  // Configuration
  materialId: string;
  materialName: string;
  materials: Array<{ id: string; name: string; pricePerGram: number; density?: number }>;
  color: string;
  colors: string[];
  infillPercent: number;
  precisionId: string;
  quantity: number;

  // Process / application (from store)
  processes: Array<{ id: string; name: string }>;
  applicationCategoryId: string | null;
  subApplicationId: string | null;
  selectedProcessKey: string | null;

  // Pricing (may come from store)
  unitPrice?: number;
  totalPrice?: number;

  // Callbacks
  onRemove: () => void;
  onConfigChange: (config: {
    materialId?: string;
    color?: string;
    infillPercent?: number;
    quantity?: number;
    applicationCategoryId?: string | null;
    subApplicationId?: string | null;
    selectedProcessKey?: string | null;
  }) => void;
  onPriceCalculated?: (unitPrice: number, totalPrice: number) => void;
  /** Place Order — navigate to checkout/orders */
  onPlaceOrder: () => void;
  /** Get Help — save to projects page and notify team */
  onGetHelp: () => void;
  isHelpLoading?: boolean;
  onCalculate?: (passed: boolean) => void;
  show3D?: boolean;
  onShow3DChange?: (show: boolean) => void;
}

// ── Which selection step we're on ──────────────────────────────────
type SelectionStep = 'category' | 'subapp' | 'process' | 'done';

export function InlinePartCard({
  id,
  name,
  thumbnailUrl,
  rawFile,
  status,
  boundingBox,
  volumeMm3,
  isManifold,
  slicer,
  materialId,
  materialName,
  materials,
  color,
  colors,
  infillPercent,
  precisionId,
  quantity,
  processes,
  applicationCategoryId,
  subApplicationId,
  selectedProcessKey,
  unitPrice: propUnitPrice,
  totalPrice: propTotalPrice,
  onRemove,
  onConfigChange,
  onPriceCalculated,
  onPlaceOrder,
  onGetHelp,
  isHelpLoading,
  onCalculate,
  show3D,
  onShow3DChange,
}: InlinePartCardProps) {
  const cardRef = useRef<HTMLDivElement>(null);

  // ── Real pricing state ──────────────────────────────────────────
  const [isCalculating, setIsCalculating] = useState(false);
  const [calcError, setCalcError]         = useState<string | null>(null);
  const [calcResult, setCalcResult]       = useState<PricingBreakdown | null>(null);
  const [slicerResult, setSlicerResult]   = useState<SlicerAnalysisResult | null>(null);

  // ── Application selection local state ─────────────────────────
  // Derive the current step from the stored values
  const deriveStep = (): SelectionStep => {
    if (!applicationCategoryId) return 'category';
    if (!subApplicationId) return 'subapp';
    if (!selectedProcessKey) return 'process';
    return 'done';
  };
  const [localStep, setLocalStep] = useState<SelectionStep>(deriveStep);

  // Local temporary selections (before confirming)
  const [tempCategoryId, setTempCategoryId] = useState<string | null>(applicationCategoryId);
  const [tempSubAppId, setTempSubAppId] = useState<string | null>(subApplicationId);
  const [tempProcessKey, setTempProcessKey] = useState<string | null>(selectedProcessKey);

  // Derived helpers
  const selectedCategory = APPLICATION_CATEGORIES.find((c) => c.id === tempCategoryId) ?? null;
  const selectedSubApp = selectedCategory?.subApplications.find((s) => s.id === tempSubAppId) ?? null;

  // Effective step: if 'done' in store, show config directly (localStep === 'done')
  const step = localStep;

  // Is FDM selected?
  const isFDM = FDM_KEYS.some((k) => tempProcessKey?.toLowerCase().includes(k.toLowerCase()));

  // Displayed prices
  const displayUnit  = calcResult?.unitPrice  ?? propUnitPrice  ?? 0;
  const displayTotal = calcResult?.totalPrice ?? propTotalPrice ?? 0;

  const animatedTotal = useAnimatedNumber(displayTotal, { durationMs: 500, decimals: 2 });
  const animatedUnit  = useAnimatedNumber(displayUnit,  { durationMs: 500, decimals: 2 });

  const isReady = status === 'ready';
  const [localShow3D, setLocalShow3D] = useState(false);
  const is3DActive   = show3D !== undefined ? show3D : localShow3D;
  const setIs3DActive = onShow3DChange !== undefined ? onShow3DChange : setLocalShow3D;

  // ── Handlers: Application selection steps ───────────────────────

  const handleSelectCategory = (cat: ApplicationCategory) => {
    setTempCategoryId(cat.id);
    setTempSubAppId(null);
    setTempProcessKey(null);
    setLocalStep('subapp');
  };

  const handleSelectSubApp = (sub: SubApplication) => {
    setTempSubAppId(sub.id);

    // If only one process available, auto-select and go to 'done'
    if (sub.processes.length === 1) {
      const pk = sub.processes[0];
      setTempProcessKey(pk);
      onConfigChange({
        applicationCategoryId: tempCategoryId,
        subApplicationId: sub.id,
        selectedProcessKey: pk,
      });
      setLocalStep('done');
    } else {
      // Multiple → show process step
      // Default-select the recommended one but let user pick
      setTempProcessKey(sub.defaultProcess);
      setLocalStep('process');
    }
  };

  const handleSelectProcess = (pk: ProcessKey) => {
    setTempProcessKey(pk);
  };

  const handleConfirmProcess = () => {
    if (!tempCategoryId || !tempSubAppId || !tempProcessKey) return;
    onConfigChange({
      applicationCategoryId: tempCategoryId,
      subApplicationId: tempSubAppId,
      selectedProcessKey: tempProcessKey,
    });
    setLocalStep('done');
  };

  const handleBackToCategory = () => {
    setTempCategoryId(null);
    setTempSubAppId(null);
    setTempProcessKey(null);
    setLocalStep('category');
    onConfigChange({ applicationCategoryId: null, subApplicationId: null, selectedProcessKey: null });
    setCalcResult(null);
  };

  const handleBackToSubApp = () => {
    setTempSubAppId(null);
    setTempProcessKey(null);
    setLocalStep('subapp');
  };

  const handleBackToProcess = () => {
    setTempProcessKey(null);
    setLocalStep('process');
    onConfigChange({ applicationCategoryId: tempCategoryId, subApplicationId: tempSubAppId, selectedProcessKey: null });
  };

  // ── Calculate handler ─────────────────────────────────────────
  const handleCalculate = async () => {
    let fileToAnalyze = rawFile;

    if (!fileToAnalyze && thumbnailUrl) {
      setIsCalculating(true);
      try {
        let response;
        if (thumbnailUrl.startsWith('blob:')) {
          response = await fetch(thumbnailUrl);
        } else {
          const storedFilename = thumbnailUrl.split('/').pop() || '';
          const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';
          const proxyUrl = `${BACKEND}/api/files/${storedFilename}`;
          response = await fetch(proxyUrl);
        }
        
        if (!response.ok) throw new Error('Failed to download file');
        
        let finalFilename = name;
        if (!finalFilename.toLowerCase().endsWith('.stl') && !finalFilename.toLowerCase().endsWith('.step') && !finalFilename.toLowerCase().endsWith('.stp')) {
          const ext = storedFilename.split('.').pop();
          if (ext) finalFilename = `${name}.${ext}`;
          else finalFilename = `${name}.stl`;
        }

        const blob = await response.blob();
        fileToAnalyze = new File([blob], finalFilename, { type: 'application/octet-stream' });
      } catch (err) {
        setCalcError('Failed to fetch original file for analysis.');
        setIsCalculating(false);
        return;
      }
    }

    if (!fileToAnalyze) {
      setCalcError('Original file not available for analysis. Please re-upload.');
      return;
    }

    setIsCalculating(true);
    setCalcError(null);
    setCalcResult(null);
    setSlicerResult(null);

    try {
      const analysis = await slicerAnalyze({
        file:          fileToAnalyze,
        infillPercent,
        layerHeight:   precisionId === '1' ? 0.3 : precisionId === '3' ? 0.1 : 0.2,
        qualityType:   precisionId === '1' ? 'draft' : precisionId === '3' ? 'high' : 'normal',
        supportEnabled: true,
      });
      setSlicerResult(analysis);

      const selectedMat = materials.find((m) => m.id === materialId);
      const pricePerGram = selectedMat?.pricePerGram ?? 2.5;

      const massGrams = analysis.slicer.filamentGrams;
      const supportVol = analysis.slicer.supportVolumeMm3;

      const materialCost = massGrams * pricePerGram;
      const supportCost  = (supportVol * 0.00124) * pricePerGram;

      const unitPrice  = materialCost + supportCost;
      const totalPrice = unitPrice * quantity;

      setCalcResult({
        unitPrice,
        totalPrice,
        materialCost,
        machineTimeCost: 0,
        supportCost,
        surfaceAreaCost: 0,
        startupCost: 0,
        margin: 0,
        marginPercent: 0,
        calculatedPrice: unitPrice,
        minimumApplied: false,
      });

      onPriceCalculated?.(unitPrice, totalPrice);
    } catch (err: unknown) {
      const e = err as { response?: { data?: { detail?: string } }; message?: string };
      const msg =
        e?.response?.data?.detail ??
        e?.message ??
        'Calculation failed. Is the slicer service running on port 8003?';
      setCalcError(msg);
    } finally {
      setIsCalculating(false);
    }
  };



  // ── Application Selection Panels ─────────────────────────────

  const AppSelectionPanel = () => (
    <div className="p-4 space-y-3">
      {/* Back breadcrumb */}
      {step !== 'category' && (
        <button
          onClick={step === 'subapp' ? handleBackToCategory : step === 'process' ? handleBackToSubApp : handleBackToCategory}
          className="flex items-center gap-1.5 text-xs text-gray-400 hover:text-white transition-colors mb-1"
        >
          <ChevronLeft className="h-3.5 w-3.5" />
          {step === 'subapp' ? 'All Categories' : step === 'process' ? `${selectedCategory?.label}` : ''}
        </button>
      )}

      {step === 'category' && (
        <>
          <div className="text-[10px] uppercase tracking-wider text-gray-500 font-semibold">Select Application</div>
          <div className="grid grid-cols-3 gap-2">
            {APPLICATION_CATEGORIES.map((cat) => (
              <button
                key={cat.id}
                onClick={() => handleSelectCategory(cat)}
                className={cn(
                  'flex flex-col items-center gap-1.5 p-2.5 rounded-xl border text-center transition-all duration-200',
                  'bg-[#111] border-[#222] hover:border-primary/60 hover:bg-primary/5 hover:shadow-[0_0_10px_rgba(var(--primary-rgb),0.15)]',
                  tempCategoryId === cat.id && 'border-primary bg-primary/10'
                )}
              >
                <span className="text-lg leading-none">{cat.icon}</span>
                <span className="text-[10px] font-medium text-white leading-tight">{cat.label}</span>
              </button>
            ))}
          </div>
        </>
      )}

      {step === 'subapp' && selectedCategory && (
        <>
          <div className="flex items-center gap-2 mb-1">
            <span className="text-lg">{selectedCategory.icon}</span>
            <div>
              <div className="text-sm font-semibold text-white">{selectedCategory.label}</div>
              <div className="text-[10px] text-gray-500">{selectedCategory.description}</div>
            </div>
          </div>
          <div className="text-[10px] uppercase tracking-wider text-gray-500 font-semibold mt-3 mb-1.5">Select Sub-Application</div>
          <div className="space-y-1.5">
            {selectedCategory.subApplications.map((sub) => (
              <button
                key={sub.id}
                onClick={() => handleSelectSubApp(sub)}
                className={cn(
                  'w-full flex items-center justify-between px-3 py-2.5 rounded-lg border text-left transition-all duration-200',
                  'bg-[#111] border-[#222] hover:border-primary/50 hover:bg-primary/5',
                )}
              >
                <span className="text-sm text-white">{sub.label}</span>
                <div className="flex items-center gap-1.5">
                  {sub.processes.map((pk) => (
                    <span key={pk} className="text-[9px] bg-[#222] text-gray-400 px-1.5 py-0.5 rounded font-mono">
                      {PROCESS_LABELS[pk]}
                    </span>
                  ))}
                  <ChevronRight className="h-3.5 w-3.5 text-gray-600" />
                </div>
              </button>
            ))}
          </div>
        </>
      )}

      {step === 'process' && selectedSubApp && (
        <>
          <div className="text-[10px] uppercase tracking-wider text-gray-500 font-semibold">Recommended Processes</div>
          <div className="text-xs text-gray-400 mb-2">Based on your application: <span className="text-white">{selectedSubApp.label}</span></div>
          <div className="space-y-2">
            {selectedSubApp.processes.map((pk, idx) => {
              const isRecommended = idx === 0 || pk === selectedSubApp.defaultProcess;
              const isSelected = tempProcessKey === pk;
              return (
                <button
                  key={pk}
                  onClick={() => handleSelectProcess(pk)}
                  className={cn(
                    'w-full flex items-center justify-between px-3 py-2.5 rounded-lg border transition-all duration-200',
                    isSelected
                      ? 'bg-primary/15 border-primary/60 shadow-[0_0_10px_rgba(var(--primary-rgb),0.15)]'
                      : 'bg-[#111] border-[#222] hover:border-primary/40 hover:bg-primary/5'
                  )}
                >
                  <div className="flex items-center gap-2">
                    <div className={cn(
                      'w-3.5 h-3.5 rounded-full border-2 transition-all',
                      isSelected ? 'border-primary bg-primary' : 'border-[#444]'
                    )} />
                    <span className="text-sm font-medium text-white">{PROCESS_LABELS[pk]}</span>
                    {isRecommended && pk === selectedSubApp.defaultProcess && (
                      <span className="text-[9px] bg-emerald-500/20 text-emerald-400 px-1.5 py-0.5 rounded font-semibold">
                        Recommended
                      </span>
                    )}
                  </div>
                </button>
              );
            })}
          </div>
          <button
            onClick={handleConfirmProcess}
            disabled={!tempProcessKey}
            className={cn(
              'w-full mt-3 flex items-center justify-center gap-2 rounded-lg px-4 py-2.5 text-sm font-semibold transition-all duration-200',
              tempProcessKey
                ? 'bg-primary/20 hover:bg-primary/30 border border-primary/40 text-primary hover:shadow-[0_0_12px_rgba(var(--primary-rgb),0.3)]'
                : 'bg-[#222] border border-[#333] text-gray-500 cursor-not-allowed'
            )}
          >
            Continue to Configure
            <ChevronRight className="h-4 w-4" />
          </button>
        </>
      )}
    </div>
  );

  // ── Main render ─────────────────────────────────────────────────
  return (
    <div
      ref={cardRef}
      className={cn(
        'relative rounded-xl border border-[#222] bg-[#181818] overflow-hidden flex flex-col',
        step !== 'done' && 'md:col-span-1',
      )}
    >
      {/* Header with thumbnail */}
      <div className="relative bg-[#111] p-4">
        <div className="flex items-center justify-between gap-3">
          {/* Thumbnail */}
          <div className="flex items-center justify-center h-16 w-16 shrink-0">
            {status === 'analyzing' ? (
              <Loader2 className="h-6 w-6 text-primary animate-spin" />
            ) : status === 'error' ? (
              <AlertCircle className="h-6 w-6 text-red-400" />
            ) : (
              <ModelThumbnail modelUrl={thumbnailUrl} className="w-14 h-14" onClick={() => setIs3DActive(true)} />
            )}
          </div>
          {/* File name + bounding box */}
          <div className="min-w-0 flex-1">
            <h3 className="font-semibold text-white text-sm truncate" title={name}>{name}</h3>
            {boundingBox && (
              <p className="text-[10px] text-gray-500 mt-0.5">
                {boundingBox[0].toFixed(1)} × {boundingBox[1].toFixed(1)} × {boundingBox[2].toFixed(1)} mm
              </p>
            )}
            {/* Selected application breadcrumb */}
            {step === 'done' && tempCategoryId && (
              <div className="flex items-center gap-1.5 mt-1 flex-wrap">
                <span className="text-[10px] bg-[#222] text-gray-400 px-1.5 py-0.5 rounded">
                  {APPLICATION_CATEGORIES.find((c) => c.id === tempCategoryId)?.icon}{' '}
                  {APPLICATION_CATEGORIES.find((c) => c.id === tempCategoryId)?.label}
                </span>
                {tempSubAppId && (
                  <span className="text-[10px] text-gray-600">›</span>
                )}
                {tempSubAppId && (
                  <span className="text-[10px] bg-[#222] text-gray-400 px-1.5 py-0.5 rounded">
                    {selectedSubApp?.label}
                  </span>
                )}
                {tempProcessKey && (
                  <>
                    <span className="text-[10px] text-gray-600">›</span>
                    <span className="text-[10px] bg-primary/20 text-primary px-1.5 py-0.5 rounded font-semibold">
                      {PROCESS_LABELS[tempProcessKey as ProcessKey] ?? tempProcessKey}
                    </span>
                  </>
                )}
                <button
                  onClick={handleBackToCategory}
                  className="text-[10px] text-gray-600 hover:text-gray-300 transition-colors underline ml-1"
                >
                  Change
                </button>
              </div>
            )}
          </div>
          {/* Remove button */}
          <button
            onClick={onRemove}
            className="p-1.5 rounded-lg hover:bg-[#222] text-gray-500 hover:text-red-400 transition-colors shrink-0"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* 3D Modal */}
      {is3DActive && thumbnailUrl && (
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          <div
            className="absolute inset-0 bg-black/60 backdrop-blur-md"
            onClick={() => setIs3DActive(false)}
          />
          <div className="relative w-[95vw] md:w-[85vw] max-w-4xl h-[60vh] md:h-[80vh] max-h-[750px] bg-background rounded-xl border border-border shadow-2xl overflow-hidden">
            <button
              onClick={() => setIs3DActive(false)}
              className="absolute top-6 right-6 z-40 p-2 rounded bg-background/80 backdrop-blur hover:bg-muted/70"
            >
              <X className="h-5 w-5" />
            </button>
            <ModelViewer className="w-full h-full" fileUrl={thumbnailUrl} />
          </div>
        </div>
      )}

      {/* Body */}
      <div className="flex-1 flex flex-col">
        {/* Application Selection Panel (shown when step !== 'done') */}
        {step !== 'done' && (
          <AppSelectionPanel />
        )}

        {/* Configuration Panel (shown when step === 'done') */}
        {step === 'done' && isReady && (
          <div className="p-4 space-y-4 flex-1">

            {/* Slicer estimates */}
            {slicerResult ? (
              <div className="rounded-lg bg-[#111] border border-[#222] p-3 space-y-2 text-xs">
                <div className="flex items-center gap-1.5 font-semibold text-primary/90 uppercase tracking-wider text-[10px]">
                  <Sparkles className="h-3.5 w-3.5 text-primary" />
                  Slicer Estimates
                </div>
                <div className="grid grid-cols-2 gap-x-4 gap-y-2 pt-1.5 border-t border-[#222]">
                  <div className="flex items-center gap-1.5 text-gray-400">
                    <Clock className="h-3.5 w-3.5 text-gray-500 shrink-0" />
                    <span>Print Time:</span>
                    <span className="text-white font-medium ml-auto font-mono">
                      {Math.floor(slicerResult.slicer.printTimeSeconds / 3600)}h{' '}
                      {Math.floor((slicerResult.slicer.printTimeSeconds % 3600) / 60)}m
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5 text-gray-400">
                    <Scale className="h-3.5 w-3.5 text-gray-500 shrink-0" />
                    <span>Mass:</span>
                    <span className="text-white font-medium ml-auto font-mono">{slicerResult.slicer.filamentGrams.toFixed(1)}g</span>
                  </div>
                  <div className="flex items-center gap-1.5 text-gray-400">
                    <Ruler className="h-3.5 w-3.5 text-gray-500 shrink-0" />
                    <span>Filament:</span>
                    <span className="text-white font-medium ml-auto font-mono">{slicerResult.slicer.filamentMeters.toFixed(1)}m</span>
                  </div>
                  <div className="flex items-center gap-1.5 text-gray-400">
                    <Layers className="h-3.5 w-3.5 text-gray-500 shrink-0" />
                    <span>Layers:</span>
                    <span className="text-white font-medium ml-auto font-mono">{slicerResult.slicer.layers}</span>
                  </div>
                </div>
              </div>
            ) : status === 'ready' && slicer ? (
              <div className="rounded-lg bg-[#111] border border-[#222] p-3 space-y-2 text-xs">
                <div className="flex items-center gap-1.5 font-semibold text-primary/90 uppercase tracking-wider text-[10px]">
                  <Sparkles className="h-3.5 w-3.5 text-primary" />
                  Slicer Estimates
                </div>
                <div className="grid grid-cols-2 gap-x-4 gap-y-2 pt-1.5 border-t border-[#222]">
                  <div className="flex items-center gap-1.5 text-gray-400">
                    <Clock className="h-3.5 w-3.5 text-gray-500 shrink-0" />
                    <span>Print Time:</span>
                    <span className="text-white font-medium ml-auto font-mono">
                      {Math.floor(slicer.printTimeSeconds / 3600)}h {Math.floor((slicer.printTimeSeconds % 3600) / 60)}m
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5 text-gray-400">
                    <Scale className="h-3.5 w-3.5 text-gray-500 shrink-0" />
                    <span>Mass:</span>
                    <span className="text-white font-medium ml-auto font-mono">{slicer.filamentGrams}g</span>
                  </div>
                </div>
              </div>
            ) : status === 'ready' && !slicer && !slicerResult ? (
              <div className="rounded-lg bg-[#111]/40 border border-[#222] p-3 text-xs text-gray-500 flex items-start gap-2">
                <AlertCircle className="h-4 w-4 text-gray-600 shrink-0 mt-0.5" />
                <div>
                  <p className="font-medium text-gray-400">Slicer Estimates Unavailable</p>
                  <p className="text-[10px] text-gray-600 mt-0.5">Only STL files support full slicer estimates.</p>
                </div>
              </div>
            ) : null}

            {/* Configuration controls */}
            <div className="space-y-3">
              {/* Material */}
              <div>
                <label className="block text-xs font-medium text-gray-300 mb-1.5">Material</label>
                <select
                  value={materialId}
                  onChange={(e) => { onConfigChange({ materialId: e.target.value }); setCalcResult(null); }}
                  className="w-full px-3 py-2 bg-[#111] border border-[#333] rounded-lg text-sm text-white focus:outline-none focus:ring-2 focus:ring-primary focus:border-transparent"
                >
                  {materials.map((mat) => (
                    <option key={mat.id} value={mat.id}>{mat.name}</option>
                  ))}
                </select>
              </div>

              {/* Color */}
              <div>
                <label className="block text-xs font-medium text-gray-300 mb-1.5">Color</label>
                <div className="flex flex-wrap gap-2">
                  {colors.map((c) => (
                    <button
                      key={c}
                      onClick={() => onConfigChange({ color: c })}
                      className={cn(
                        'w-7 h-7 rounded-full border-2 transition-all',
                        color === c ? 'border-primary scale-110' : 'border-[#444] hover:border-[#555]'
                      )}
                      style={{ backgroundColor: c.toLowerCase() }}
                      title={c}
                    />
                  ))}
                </div>
              </div>

              {/* Infill — only for FDM */}
              {isFDM && (
                <div>
                  <label className="block text-xs font-medium text-gray-300 mb-1.5">
                    Infill: {infillPercent}%
                  </label>
                  <input
                    type="range"
                    min="10"
                    max="100"
                    step="5"
                    value={infillPercent}
                    onChange={(e) => { onConfigChange({ infillPercent: parseInt(e.target.value) }); setCalcResult(null); }}
                    className="w-full h-2 bg-[#111] rounded-lg appearance-none cursor-pointer accent-primary"
                  />
                  <div className="flex justify-between text-xs text-gray-400 mt-1">
                    <span>Light</span>
                    <span>Solid</span>
                  </div>
                </div>
              )}

              {/* Quantity */}
              <div>
                <label className="block text-xs font-medium text-gray-300 mb-1.5">Quantity</label>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => quantity > 1 && onConfigChange({ quantity: quantity - 1 })}
                    disabled={quantity <= 1}
                    className="h-8 w-8 rounded-lg border border-[#333] flex items-center justify-center hover:bg-[#222] disabled:opacity-50 disabled:cursor-not-allowed text-white"
                  >
                    -
                  </button>
                  <input
                    type="number"
                    min="1"
                    max="999"
                    value={quantity}
                    onChange={(e) => {
                      const val = parseInt(e.target.value) || 1;
                      onConfigChange({ quantity: Math.max(1, Math.min(999, val)) });
                      setCalcResult(null);
                    }}
                    className="h-8 w-14 px-2 text-center border border-[#333] rounded-lg bg-[#111] text-white focus:outline-none focus:ring-2 focus:ring-primary"
                  />
                  <button
                    onClick={() => { onConfigChange({ quantity: quantity + 1 }); setCalcResult(null); }}
                    className="h-8 w-8 rounded-lg border border-[#333] flex items-center justify-center hover:bg-[#222] text-white"
                  >
                    +
                  </button>
                </div>
              </div>

              {/* Calculate button */}
              <button
                id={`btn-calculate-${id}`}
                onClick={handleCalculate}
                disabled={isCalculating || (!rawFile && !thumbnailUrl)}
                className={cn(
                  'w-full flex items-center justify-center gap-2 rounded-lg px-4 py-2.5 text-sm font-semibold transition-all duration-200',
                  (rawFile || thumbnailUrl) && !isCalculating
                    ? 'bg-primary/20 hover:bg-primary/30 border border-primary/40 text-primary hover:shadow-[0_0_12px_rgba(var(--primary-rgb),0.3)]'
                    : 'bg-[#222] border border-[#333] text-gray-500 cursor-not-allowed'
                )}
              >
                {isCalculating ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Analyzing &amp; Calculating…
                  </>
                ) : calcResult ? (
                  <>
                    <RefreshCw className="h-4 w-4" />
                    Recalculate
                  </>
                ) : (
                  <>
                    <Calculator className="h-4 w-4" />
                    Calculate Price
                  </>
                )}
              </button>

              {/* Error */}
              {calcError && (
                <div className="flex items-start gap-2 rounded-lg bg-red-500/10 border border-red-500/20 p-2.5 text-xs">
                  <AlertCircle className="h-3.5 w-3.5 text-red-400 shrink-0 mt-0.5" />
                  <p className="text-red-400 leading-relaxed">{calcError}</p>
                </div>
              )}

              {/* Price breakdown mini-panel */}
              {calcResult && (
                <div className="rounded-lg bg-[#111] border border-[#222] p-3 text-xs space-y-1.5">
                  <div className="text-[10px] uppercase tracking-wider text-gray-500 font-semibold mb-2">Price Breakdown</div>
                  <div className="flex justify-between text-gray-400">
                    <span>Base Material</span>
                    <span className="font-mono text-white">₹{calcResult.materialCost.toFixed(2)}</span>
                  </div>
                  {calcResult.supportCost > 0 && (
                    <div className="flex justify-between text-gray-400">
                      <span>Support Penalty</span>
                      <span className="font-mono text-white">₹{calcResult.supportCost.toFixed(2)}</span>
                    </div>
                  )}
                  <div className="flex justify-between text-emerald-400 font-semibold pt-1 border-t border-[#222]">
                    <span>Unit Price</span>
                    <span className="font-mono">₹{calcResult.unitPrice.toFixed(2)}</span>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Analyzing / Error state when step=done but status not ready */}
        {step === 'done' && !isReady && (
          <div className="flex flex-col items-center justify-center flex-1 p-8 gap-2">
            {status === 'analyzing' && (
              <>
                <Loader2 className="h-8 w-8 text-primary animate-spin" />
                <p className="text-sm text-gray-400">Analyzing file…</p>
              </>
            )}
            {status === 'error' && (
              <p className="text-sm text-red-400">Failed to analyze file</p>
            )}
          </div>
        )}
      </div>

      {/* ── Footer: Price + Place Order / Get Help ─── */}
      {step === 'done' && isReady && (
        <div className="mt-auto border-t border-[#333] bg-[#171717]">

          {/* Price row */}
          <div
            className={cn(
              'px-4 py-2.5 transition-all duration-300',
              isCalculating
                ? 'bg-cyan-500/10 shadow-[inset_0_0_0_1px_rgba(34,211,238,0.2),0_0_16px_rgba(34,211,238,0.28)]'
                : 'bg-[#181818]'
            )}
          >
            <span className="text-[10px] uppercase tracking-wide text-gray-400">Instant Price</span>
            <div className="flex items-end gap-3 mt-0.5">
              <span className="font-mono text-[28px] leading-none font-semibold tracking-tight text-cyan-300">
                ₹{animatedTotal.toLocaleString('en-IN', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}
              </span>
              <span className="text-[11px] text-emerald-300/90 pb-1">
                ₹{animatedUnit.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} / part
              </span>
            </div>
          </div>

          {/* Action buttons */}
          <div className="grid grid-cols-2 border-t border-[#333]">
            {/* Place Order */}
            <button
              onClick={onPlaceOrder}
              disabled={!calcResult}
              className={cn(
                'flex items-center justify-center gap-2 py-3 text-sm font-semibold transition-all border-r border-[#333]',
                calcResult
                  ? 'bg-emerald-600 hover:bg-emerald-500 text-white'
                  : 'bg-[#1a1a1a] text-gray-600 cursor-not-allowed'
              )}
            >
              <ShoppingCart className="h-4 w-4" />
              Place Order
            </button>

            {/* Get Help */}
            <button
              onClick={onGetHelp}
              disabled={isHelpLoading}
              className={cn(
                'flex items-center justify-center gap-2 py-3 text-sm font-semibold transition-all',
                isHelpLoading
                  ? 'bg-amber-600/10 text-amber-500/50 cursor-not-allowed border-amber-600/10'
                  : 'bg-amber-600/20 hover:bg-amber-600/30 text-amber-400 border-amber-600/20 hover:shadow-[0_0_12px_rgba(217,119,6,0.2)]'
              )}
            >
              {isHelpLoading ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin text-amber-500" />
                  Submitting...
                </>
              ) : (
                <>
                  <HelpCircle className="h-4 w-4" />
                  Get Help
                </>
              )}
            </button>
          </div>

          {isCalculating && (
            <div className="flex items-center gap-2 px-4 py-1.5 border-t border-cyan-500/20 bg-cyan-500/5 text-[11px] text-cyan-300">
              <Loader2 className="h-3 w-3 animate-spin" />
              Contacting slicer &amp; pricing services…
            </div>
          )}
        </div>
      )}
    </div>
  );
}
