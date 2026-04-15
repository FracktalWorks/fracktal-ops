import { useRef, useState } from 'react';
import { X, Check, Loader2, ShoppingCart } from 'lucide-react';
import { cn } from '@/lib/utils';
import { ModelThumbnail } from './ModelThumbnail';
import { usePriceCalculator } from '@/hooks/usePriceCalculator';
import { useAnimatedNumber } from '@/hooks/useAnimatedNumber';

export interface InlinePartCardProps {
  id: string;
  name: string;
  thumbnailUrl?: string;
  status: 'analyzing' | 'ready' | 'error';
  boundingBox?: [number, number, number];
  
  // Configuration
  materialId: string;
  materials: Array<{ id: string; name: string; pricePerGram: number }>;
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
  getCartTargetRect?: () => DOMRect | null;
  onCartReceipt?: () => void;
}

export function InlinePartCard({
  id,
  name,
  thumbnailUrl,
  status,
  boundingBox,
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
  getCartTargetRect,
  onCartReceipt,
}: InlinePartCardProps) {
  const [isAdding, setIsAdding] = useState(false);
  const [isFlying, setIsFlying] = useState(false);
  const [flightTransform, setFlightTransform] = useState('translate3d(0px, 0px, 0) scale(1) rotate(0deg)');
  const cardRef = useRef<HTMLDivElement>(null);

  const selectedMaterial = materials.find((mat) => mat.id === materialId) ?? null;
  const { unitPrice: calculatedUnitPrice, totalPrice: calculatedTotalPrice, isRecalculating } = usePriceCalculator({
    material: selectedMaterial,
    color,
    infillPercent,
    quantity,
  });
  const animatedTotal = useAnimatedNumber(calculatedTotalPrice || totalPrice || 0, { durationMs: 500, decimals: 2 });
  const animatedUnit = useAnimatedNumber(calculatedUnitPrice || unitPrice || 0, { durationMs: 500, decimals: 2 });

  const handleAddToCart = async () => {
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

  const isReady = status === 'ready';

  return (
    <div
      ref={cardRef}
      className={cn(
        'bg-[#1a1a1a] rounded-xl border border-[#333] overflow-hidden hover:shadow-lg transition-all duration-300 flex h-full min-h-[610px] flex-col',
        isAdding && 'scale-[0.985] opacity-95',
        isFlying && 'pointer-events-none'
      )}
      style={{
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
      {/* Header with thumbnail and remove button */}
      <div className="relative bg-[#111] p-4">
        <button
          onClick={onRemove}
          className="absolute top-2 right-2 z-10 p-1.5 bg-[#2a2a2a] rounded-full shadow-sm hover:bg-red-900/20 hover:text-red-500 transition-colors text-gray-400"
        >
          <X className="h-4 w-4" />
        </button>
        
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
            <ModelThumbnail modelUrl={thumbnailUrl} className="w-32 h-32" />
          )}
        </div>
      </div>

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
                min="10"
                max="100"
                step="5"
                value={infillPercent}
                onChange={(e) => onConfigChange({ infillPercent: parseInt(e.target.value) })}
                className="w-full h-2 bg-[#111] rounded-lg appearance-none cursor-pointer accent-primary"
              />
              <div className="flex justify-between text-xs text-gray-400 mt-1">
                <span>Light</span>
                <span>Solid</span>
              </div>
            </div>

            {/* Quantity */}
            <div>
              <label className="block text-xs font-medium text-gray-300 mb-1.5">
                Quantity
              </label>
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
                  }}
                  className="h-8 w-14 px-2 text-center border border-[#333] rounded-lg bg-[#111] text-white focus:outline-none focus:ring-2 focus:ring-primary"
                />
                <button
                  onClick={() => onConfigChange({ quantity: quantity + 1 })}
                  className="h-8 w-8 rounded-lg border border-[#333] flex items-center justify-center hover:bg-[#222] text-white"
                >
                  +
                </button>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Price and Add to Cart Footer */}
      {isReady && (
        <div className="mt-auto border-t border-[#333] bg-[#171717]">
          <div className="grid grid-cols-[1fr_1.2fr]">
            <div
              className={cn(
                'flex flex-col justify-center px-4 py-2.5 transition-all duration-300',
                isRecalculating
                  ? 'bg-cyan-500/10 shadow-[inset_0_0_0_1px_rgba(34,211,238,0.2),0_0_16px_rgba(34,211,238,0.28)] animate-price-recalc-glow'
                  : 'bg-[#181818]'
              )}
            >
              <span className="text-[10px] uppercase tracking-wide text-gray-400">Instant Price</span>
              <span className="font-mono text-[28px] leading-none font-semibold tracking-tight text-cyan-300">
                ₹{animatedTotal.toLocaleString('en-IN', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}
              </span>
              <span className="mt-1 text-[11px] text-emerald-300/90">
                ₹{animatedUnit.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} / part
              </span>
            </div>

            <button
              onClick={handleAddToCart}
              disabled={isAdding}
              className={cn(
                'h-full min-h-[74px] font-semibold transition-all flex items-center justify-center gap-2 text-white',
                isAdding
                  ? 'bg-emerald-700'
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
                  <ShoppingCart className="h-4 w-4" />
                  Add to Cart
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
  );
}
