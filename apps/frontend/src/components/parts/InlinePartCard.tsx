import { useRef, useState, useEffect } from 'react';
import {
  X,
  Check,
  Loader2,
  Clock,
  Layers,
  Scale,
  Ruler,
  Sparkles,
  AlertCircle,
  HelpCircle,
  Calculator,
  ChevronLeft,
  CheckCircle2,
  XCircle,
  Phone,
} from 'lucide-react';
import type { SlicerData } from '@/types/customer';
import { ModelViewer } from '@/components/quote/ModelViewer';
import { cn } from '@/lib/utils';
import { ModelThumbnail } from './ModelThumbnail';
import { usePriceCalculator } from '@/hooks/usePriceCalculator';
import { useAnimatedNumber } from '@/hooks/useAnimatedNumber';
import {
  runPrintabilityTests,
  allTestsPassed,
  type TestResult,
} from '@/lib/printabilityTests';

export interface InlinePartCardProps {
  id: string;
  name: string;
  thumbnailUrl?: string;
  status: 'analyzing' | 'ready' | 'error';
  boundingBox?: [number, number, number];
  volumeMm3?: number;
  isManifold?: boolean;
  slicer?: SlicerData;

  // Configuration
  materialId: string;
  materials: Array<{ id: string; name: string; pricePerGram: number; density?: number }>;
  color: string;
  colors: string[];
  infillPercent: number;
  quantity: number;

  // Pricing
  unitPrice?: number;
  totalPrice?: number;

  // Callbacks
  onRemove: () => void;
  onConfigChange: (config: {
    materialId?: string;
    color?: string;
    infillPercent?: number;
    quantity?: number;
  }) => void;
  onAddToCart: () => void;
  /** Called when Calculate is first triggered (used to save the project) */
  onCalculate?: (passed: boolean) => void;
  getCartTargetRect?: () => DOMRect | null;
  onCartReceipt?: () => void;
  show3D?: boolean;
  onShow3DChange?: (show: boolean) => void;
}

// ─── Card faces ────────────────────────────────────────────────
type CardFace = 'front' | 'back';

// Simulated test reveal delay (ms between each test appearing)
const TEST_REVEAL_MS = 500;
// Pause after all tests pass before auto-adding to cart
const AUTO_CART_DELAY_MS = 2500;

export function InlinePartCard({
  id,
  name,
  thumbnailUrl,
  status,
  boundingBox,
  volumeMm3,
  isManifold,
  slicer,
  materialId,
  materials,
  color,
  colors,
  infillPercent,
  quantity,
  unitPrice,
  totalPrice,
  onRemove,
  onConfigChange,
  onAddToCart,
  onCalculate,
  getCartTargetRect,
  onCartReceipt,
  show3D,
  onShow3DChange,
}: InlinePartCardProps) {
  const [isAdding, setIsAdding] = useState(false);
  const [isFlying, setIsFlying] = useState(false);
  const [flightTransform, setFlightTransform] = useState(
    'translate3d(0px, 0px, 0) scale(1) rotate(0deg)'
  );
  const cardRef = useRef<HTMLDivElement>(null);

  // ── 3D flip state ────────────────────────────────────────────
  const [face, setFace] = useState<CardFace>('front');
  const [isCalculating, setIsCalculating] = useState(false);
  const [testResults, setTestResults] = useState<TestResult[]>([]);
  const [revealedCount, setRevealedCount] = useState(0);
  const [testsDone, setTestsDone] = useState(false);
  const [showHelp, setShowHelp] = useState(false);

  const selectedMaterial = materials.find((mat) => mat.id === materialId) ?? null;
  const {
    unitPrice: calculatedUnitPrice,
    totalPrice: calculatedTotalPrice,
    isRecalculating,
  } = usePriceCalculator({
    material: selectedMaterial,
    color,
    infillPercent,
    quantity,
    volumeMm3,
  });
  const animatedTotal = useAnimatedNumber(calculatedTotalPrice || totalPrice || 0, {
    durationMs: 500,
    decimals: 2,
  });
  const animatedUnit = useAnimatedNumber(calculatedUnitPrice || unitPrice || 0, {
    durationMs: 500,
    decimals: 2,
  });

  // ── Flight-to-cart animation ─────────────────────────────────
  const handleAddToCartAnimation = async () => {
    if (isAdding) return;
    setIsAdding(true);

    const sourceRect = cardRef.current?.getBoundingClientRect();
    const targetRect = getCartTargetRect?.();

    if (sourceRect && targetRect) {
      const sourceCenterX = sourceRect.left + sourceRect.width / 2;
      const sourceCenterY = sourceRect.top + sourceRect.height / 2;
      const targetCenterX = targetRect.left + targetRect.width / 2;
      const targetCenterY = targetRect.top + targetRect.height / 2;
      const deltaX = targetCenterX - sourceCenterX;
      const deltaY = targetCenterY - sourceCenterY;

      setIsFlying(true);
      setFlightTransform('translate3d(0px, 0px, 0) scale(1) rotate(0deg)');
      window.requestAnimationFrame(() => {
        setFlightTransform(
          `translate3d(${deltaX.toFixed(2)}px, ${deltaY.toFixed(2)}px, 0) scale(0.2) rotate(-10deg)`
        );
      });
      window.setTimeout(() => {
        onAddToCart();
        onCartReceipt?.();
      }, 420);
      window.setTimeout(() => {
        setIsFlying(false);
        setFlightTransform('translate3d(0px, 0px, 0) scale(1) rotate(0deg)');
        setIsAdding(false);
      }, 700);
      return;
    }

    onAddToCart();
    setTimeout(() => setIsAdding(false), 600);
  };

  // ── Calculate handler ────────────────────────────────────────
  const handleCalculate = async () => {
    if (isCalculating) return;

    // Save the project snapshot
    onCalculate?.(false);

    // Flip to back face
    setFace('back');
    setIsCalculating(true);
    setTestResults([]);
    setRevealedCount(0);
    setTestsDone(false);
    setShowHelp(false);

    // Run all tests
    const results = runPrintabilityTests({
      materialId,
      color,
      quantity,
      infillPercent,
      boundingBox,
      volumeMm3,
      isManifold,
    });

    // Reveal tests one-by-one
    for (let i = 0; i < results.length; i++) {
      await new Promise<void>((resolve) =>
        window.setTimeout(resolve, TEST_REVEAL_MS)
      );
      setRevealedCount(i + 1);
      setTestResults(results.slice(0, i + 1));
    }

    setIsCalculating(false);
    setTestsDone(true);

    const passed = allTestsPassed(results);
    onCalculate?.(passed);

    if (passed) {
      // Auto-add to cart after brief success pause
      await new Promise<void>((resolve) =>
        window.setTimeout(resolve, AUTO_CART_DELAY_MS)
      );
      setFace('front');
      handleAddToCartAnimation();
    }
    // If failed, stay on back face — user sees errors + Help button
  };

  const handleFlipBack = () => {
    setFace('front');
    setTestResults([]);
    setRevealedCount(0);
    setTestsDone(false);
    setShowHelp(false);
  };

  const isReady = status === 'ready';
  const [localShow3D, setLocalShow3D] = useState(false);
  const is3DActive = show3D !== undefined ? show3D : localShow3D;
  const setIs3DActive =
    onShow3DChange !== undefined ? onShow3DChange : setLocalShow3D;

  const hasErrors = testsDone && !allTestsPassed(testResults);
  const failedTests = testResults.filter((t) => !t.passed);
  const passedTests = testResults.filter((t) => t.passed);

  return (
    <div
      ref={cardRef}
      className={cn(
        'relative',
        isAdding && 'scale-[0.985] opacity-95',
        isFlying && 'pointer-events-none'
      )}
      style={{
        perspective: '1200px',
        transform: flightTransform,
        opacity: isFlying ? 0.25 : undefined,
        filter: isFlying ? 'saturate(0.8) blur(0.2px)' : undefined,
        transition: isFlying
          ? 'transform 620ms cubic-bezier(0.15, 0.74, 0.24, 1), opacity 620ms ease, filter 620ms ease'
          : undefined,
        transformOrigin: 'center center',
        zIndex: isFlying ? 60 : undefined,
      }}
    >
      {/* ── Card flipper — NOTE: NO overflow-hidden here, it breaks preserve-3d ── */}
      <div
        className="relative w-full min-h-[740px]"
        style={{
          transformStyle: 'preserve-3d',
          transform: face === 'back' ? 'rotateY(180deg)' : 'rotateY(0deg)',
          transition: 'transform 700ms ease-in-out',
        }}
      >
        {/* ══════════════════════════════════════════════════════
            FRONT FACE
        ══════════════════════════════════════════════════════ */}
        <div
          className="absolute inset-0 flex flex-col bg-[#1a1a1a] rounded-xl border border-[#333] overflow-hidden hover:shadow-lg"
          style={{
            backfaceVisibility: 'hidden',
            WebkitBackfaceVisibility: 'hidden',
            transform: 'rotateY(0deg)',
          }}
        >
          {/* Header with thumbnail */}
          <div className="relative bg-[#111] p-4">
            <div className="flex items-center justify-center h-40">
              {status === 'analyzing' ? (
                <div className="flex flex-col items-center gap-2">
                  <Loader2 className="h-8 w-8 text-primary animate-spin" />
                  <p className="text-sm text-gray-400">Analyzing...</p>
                </div>
              ) : status === 'error' ? (
                <div className="text-center">
                  <p className="text-sm text-red-400">Failed to analyze</p>
                </div>
              ) : (
                <ModelThumbnail
                  modelUrl={thumbnailUrl}
                  className="w-32 h-32"
                  onClick={() => setIs3DActive(true)}
                />
              )}
            </div>
          </div>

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

          {/* Content */}
          <div className="p-4 space-y-4 flex-1">
            {/* File name */}
            <div>
              <h3 className="font-semibold text-white truncate" title={name}>
                {name}
              </h3>
              {boundingBox && (
                <p className="text-xs text-gray-400 mt-1">
                  {boundingBox[0].toFixed(1)} × {boundingBox[1].toFixed(1)} × {boundingBox[2].toFixed(1)} mm
                </p>
              )}
            </div>

            {/* Slicer Estimates */}
            {status === 'ready' && slicer && (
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
                      {Math.floor(slicer.printTimeSeconds / 3600)}h{' '}
                      {Math.floor((slicer.printTimeSeconds % 3600) / 60)}m
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5 text-gray-400">
                    <Scale className="h-3.5 w-3.5 text-gray-500 shrink-0" />
                    <span>Mass:</span>
                    <span className="text-white font-medium ml-auto font-mono">
                      {slicer.filamentGrams}g
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5 text-gray-400">
                    <Ruler className="h-3.5 w-3.5 text-gray-500 shrink-0" />
                    <span>Filament:</span>
                    <span className="text-white font-medium ml-auto font-mono">
                      {slicer.filamentMeters.toFixed(1)}m
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5 text-gray-400">
                    <Layers className="h-3.5 w-3.5 text-gray-500 shrink-0" />
                    <span>Layers:</span>
                    <span className="text-white font-medium ml-auto font-mono">
                      {slicer.layers}
                    </span>
                  </div>
                </div>
                <div className="grid grid-cols-3 gap-1 pt-2 border-t border-[#222] text-[10px] text-center text-gray-500">
                  <div>
                    <div className="font-mono text-white text-[11px] font-semibold">
                      {(slicer.infillVolumeMm3 / 1000).toFixed(1)} cm³
                    </div>
                    <div className="mt-0.5">Infill</div>
                  </div>
                  <div>
                    <div className="font-mono text-white text-[11px] font-semibold">
                      {(slicer.shellVolumeMm3 / 1000).toFixed(1)} cm³
                    </div>
                    <div className="mt-0.5">Shell</div>
                  </div>
                  <div>
                    <div className="font-mono text-white text-[11px] font-semibold">
                      {(slicer.supportVolumeMm3 / 1000).toFixed(1)} cm³
                    </div>
                    <div className="mt-0.5">Support</div>
                  </div>
                </div>
              </div>
            )}

            {status === 'ready' && !slicer && (
              <div className="rounded-lg bg-[#111]/40 border border-[#222] p-3 text-xs text-gray-500 flex items-start gap-2">
                <AlertCircle className="h-4 w-4 text-gray-600 shrink-0 mt-0.5" />
                <div>
                  <p className="font-medium text-gray-400">Slicer Estimates Unavailable</p>
                  <p className="text-[10px] text-gray-600 mt-0.5">
                    Only STL files support full slicer estimates and layers breakdown.
                  </p>
                </div>
              </div>
            )}

            {/* Configuration */}
            {status === 'ready' && (
              <div className="space-y-3">
                {/* Material */}
                <div>
                  <label className="block text-xs font-medium text-gray-300 mb-1.5">
                    Material
                  </label>
                  <select
                    value={materialId}
                    onChange={(e) => onConfigChange({ materialId: e.target.value })}
                    className="w-full px-3 py-2 bg-[#111] border border-[#333] rounded-lg text-sm text-white focus:outline-none focus:ring-2 focus:ring-primary focus:border-transparent"
                  >
                    {materials.map((mat) => (
                      <option key={mat.id} value={mat.id}>
                        {mat.name}
                      </option>
                    ))}
                  </select>
                </div>

                {/* Color */}
                <div>
                  <label className="block text-xs font-medium text-gray-300 mb-1.5">
                    Color
                  </label>
                  <div className="flex flex-wrap gap-2">
                    {colors.map((c) => (
                      <button
                        key={c}
                        onClick={() => onConfigChange({ color: c })}
                        className={cn(
                          'w-7 h-7 rounded-full border-2 transition-all',
                          color === c
                            ? 'border-primary scale-110'
                            : 'border-[#444] hover:border-[#555]'
                        )}
                        style={{ backgroundColor: c.toLowerCase() }}
                        title={c}
                      />
                    ))}
                  </div>
                </div>

                {/* Infill */}
                <div>
                  <label className="block text-xs font-medium text-gray-300 mb-1.5">
                    Infill: {infillPercent}%
                  </label>
                  <input
                    type="range"
                    min="0"
                    max="100"
                    step="5"
                    value={infillPercent}
                    onChange={(e) =>
                      onConfigChange({ infillPercent: parseInt(e.target.value) })
                    }
                    className="w-full h-2 bg-[#111] rounded-lg appearance-none cursor-pointer accent-primary"
                  />
                  <div className="flex justify-between text-xs text-gray-400 mt-1">
                    <span>Light</span>
                    <span>Solid</span>
                  </div>
                </div>

                {/* Quantity + Inline Price */}
                <div>
                  <div className="flex items-end justify-between mb-1.5">
                    <label className="block text-xs font-medium text-gray-300">
                      Quantity
                    </label>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() =>
                        quantity > 1 && onConfigChange({ quantity: quantity - 1 })
                      }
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
                      }}
                      className="h-8 w-14 px-2 text-center border border-[#333] rounded-lg bg-[#111] text-white focus:outline-none focus:ring-2 focus:ring-primary"
                    />
                    <button
                      onClick={() => onConfigChange({ quantity: quantity + 1 })}
                      className="h-8 w-8 rounded-lg border border-[#333] flex items-center justify-center hover:bg-[#222] text-white"
                    >
                      +
                    </button>
                    {/* Inline Price — right of quantity */}
                    <div
                      className={cn(
                        'ml-auto flex flex-col items-end transition-all duration-300 px-2 py-1 rounded-lg',
                        isRecalculating
                          ? 'bg-cyan-500/10 shadow-[inset_0_0_0_1px_rgba(34,211,238,0.2)] animate-price-recalc-glow'
                          : ''
                      )}
                    >
                      <span className="text-[9px] uppercase tracking-wide text-gray-400">
                        Instant Price
                      </span>
                      <span className="font-mono text-[20px] leading-none font-semibold tracking-tight text-cyan-300">
                        ₹
                        {animatedTotal.toLocaleString('en-IN', {
                          minimumFractionDigits: 0,
                          maximumFractionDigits: 0,
                        })}
                      </span>
                      <span className="text-[10px] text-emerald-300/90">
                        ₹
                        {animatedUnit.toLocaleString('en-IN', {
                          minimumFractionDigits: 2,
                          maximumFractionDigits: 2,
                        })}{' '}
                        / part
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Footer: Help + Calculate */}
          {isReady && (
            <div className="mt-auto border-t border-[#333] bg-[#171717]">
              <div className="grid grid-cols-[1.25fr_0.75fr]">
                {/* Help Button */}
                <div className="flex flex-col items-start justify-center px-3 py-2.5 bg-[#181818]">
                  <button
                    className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-[#333] hover:border-cyan-500/50 hover:bg-cyan-500/10 text-gray-300 hover:text-cyan-300 text-[11px] font-medium transition-all duration-200 w-full"
                    onClick={() => window.open('mailto:support@fracktal.in', '_blank')}
                  >
                    <HelpCircle className="h-3.5 w-3.5 shrink-0" />
                    <span className="truncate">Need help to fill?</span>
                  </button>
                </div>

                {/* Calculate Button */}
                <button
                  onClick={handleCalculate}
                  disabled={isAdding || isCalculating}
                  className={cn(
                    'h-full min-h-[74px] font-semibold transition-all flex items-center justify-center gap-2 text-white',
                    isAdding || isCalculating
                      ? 'bg-emerald-700 cursor-not-allowed'
                      : 'bg-emerald-600 hover:bg-emerald-500'
                  )}
                >
                  {isAdding ? (
                    <>
                      <Check className="h-4 w-4" />
                      Added!
                    </>
                  ) : (
                    <>
                      <Calculator className="h-4 w-4" />
                      Calculate
                    </>
                  )}
                </button>
              </div>

              {isRecalculating && (
                <div className="flex items-center gap-2 px-4 py-1.5 border-t border-cyan-500/20 bg-cyan-500/5 text-[11px] text-cyan-300">
                  <Loader2 className="h-3 w-3 animate-spin" />
                  Recalculating...
                </div>
              )}
            </div>
          )}
        </div>

        {/* ══════════════════════════════════════════════════════
            BACK FACE — Test Results
        ══════════════════════════════════════════════════════ */}
        <div
          className="absolute inset-0 flex flex-col bg-[#0f0f0f] rounded-xl border border-[#333] overflow-hidden shadow-lg"
          style={{
            backfaceVisibility: 'hidden',
            WebkitBackfaceVisibility: 'hidden',
            transform: 'rotateY(180deg)',
          }}
        >
          {/* Back header */}
          <div className="flex items-center justify-between px-4 py-3 border-b border-[#222] bg-[#111]">
            <button
              onClick={handleFlipBack}
              className="flex items-center gap-1.5 text-xs text-gray-400 hover:text-white transition-colors"
            >
              <ChevronLeft className="h-4 w-4" />
              Back
            </button>
            <div className="flex items-center gap-2">
              <span className="text-xs font-medium text-gray-300 truncate max-w-[140px]">
                {name}
              </span>
            </div>
            <div className="w-14" /> {/* spacer */}
          </div>

          {/* Test results panel */}
          <div className="flex-1 overflow-y-auto p-4 space-y-2">
            {/* Status header */}
            <div className="flex items-center gap-2 mb-3">
              {isCalculating ? (
                <>
                  <Loader2 className="h-4 w-4 text-cyan-400 animate-spin" />
                  <span className="text-sm text-cyan-300 font-medium">Running checks…</span>
                </>
              ) : testsDone && !hasErrors ? (
                <>
                  <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                  <span className="text-sm text-emerald-300 font-medium">
                    All checks passed! Adding to cart…
                  </span>
                </>
              ) : testsDone && hasErrors ? (
                <>
                  <XCircle className="h-4 w-4 text-red-400" />
                  <span className="text-sm text-red-300 font-medium">
                    {failedTests.length} issue{failedTests.length > 1 ? 's' : ''} found
                  </span>
                </>
              ) : null}
            </div>

            {/* Test rows */}
            <div className="space-y-1.5">
              {testResults.map((result, idx) => (
                <div
                  key={result.id}
                  className={cn(
                    'flex items-start gap-2.5 rounded-lg px-3 py-2.5 text-xs border transition-all duration-300',
                    result.passed
                      ? 'bg-emerald-500/5 border-emerald-500/20'
                      : 'bg-red-500/8 border-red-500/25'
                  )}
                  style={{
                    animationDelay: `${idx * 50}ms`,
                    animation: 'fadeInUp 0.25s ease-out forwards',
                  }}
                >
                  {result.passed ? (
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400 shrink-0 mt-0.5" />
                  ) : (
                    <XCircle className="h-3.5 w-3.5 text-red-400 shrink-0 mt-0.5" />
                  )}
                  <div className="flex-1 min-w-0">
                    <div className={cn(
                      'font-medium',
                      result.passed ? 'text-emerald-300' : 'text-red-300'
                    )}>
                      {result.label}
                    </div>
                    {/* What was checked — always shown */}
                    {result.checkDetail && (
                      <div className="text-[10px] mt-0.5 font-mono leading-snug text-gray-500">
                        ↳ {result.checkDetail}
                      </div>
                    )}
                    {/* Error message — only on failure */}
                    {!result.passed && result.errorMessage && (
                      <div className="text-red-400/80 text-[11px] mt-1 leading-snug">
                        {result.errorMessage}
                      </div>
                    )}
                  </div>
                </div>
              ))}

              {/* Pending test skeletons */}
              {isCalculating &&
                Array.from({ length: Math.max(0, 8 - revealedCount) }).map(
                  (_, i) => (
                    <div
                      key={`skeleton-${i}`}
                      className="flex items-center gap-2.5 rounded-lg px-3 py-2.5 border border-[#222] bg-[#161616]"
                    >
                      <div className="h-3.5 w-3.5 rounded-full bg-[#2a2a2a] animate-pulse shrink-0" />
                      <div className="h-3 w-28 rounded bg-[#2a2a2a] animate-pulse" />
                    </div>
                  )
                )}
            </div>

            {/* Help panel — only shown when there are errors */}
            {hasErrors && (
              <div className="mt-4 space-y-2">
                {/* Toggle */}
                <button
                  onClick={() => setShowHelp((v) => !v)}
                  className="w-full flex items-center justify-between px-3 py-2 rounded-lg border border-cyan-500/30 bg-cyan-500/8 text-cyan-300 text-xs font-medium hover:bg-cyan-500/15 transition-all"
                >
                  <span className="flex items-center gap-1.5">
                    <HelpCircle className="h-3.5 w-3.5" />
                    How to fix these issues?
                  </span>
                  <span className="text-[10px] opacity-60">{showHelp ? '▲' : '▼'}</span>
                </button>

                {showHelp && (
                  <div className="rounded-lg border border-[#222] bg-[#141414] p-3 space-y-3">
                    {failedTests.map((t) => (
                      <div key={t.id} className="space-y-0.5">
                        <p className="text-xs font-semibold text-red-300">{t.label}</p>
                        <p className="text-[11px] text-gray-400 leading-snug">
                          {t.helpText ?? t.errorMessage}
                        </p>
                      </div>
                    ))}
                    <div className="pt-2 border-t border-[#222]">
                      <button
                        className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white text-xs font-semibold transition-all"
                        onClick={() =>
                          window.open('mailto:support@fracktal.in', '_blank')
                        }
                      >
                        <Phone className="h-3.5 w-3.5" />
                        Contact Support
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Back footer */}
          <div className="border-t border-[#222] bg-[#111] p-3 flex gap-2">
            <button
              onClick={handleFlipBack}
              className="flex-1 py-2 rounded-lg border border-[#333] text-gray-300 hover:bg-[#1e1e1e] text-xs font-medium transition-all"
            >
              Edit Config
            </button>
            {hasErrors && (
              <button
                onClick={handleCalculate}
                className="flex-1 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold flex items-center justify-center gap-1.5 transition-all"
              >
                <Calculator className="h-3.5 w-3.5" />
                Re-check
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Inline keyframe for test row entrance */}
      <style>{`
        @keyframes fadeInUp {
          from { opacity: 0; transform: translateY(6px); }
          to   { opacity: 1; transform: translateY(0); }
        }
      `}</style>
    </div>
  );
}
