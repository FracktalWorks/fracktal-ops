import { useState } from 'react';
import { X, Check, Loader2, ShoppingCart } from 'lucide-react';
import { cn } from '@/lib/utils';
import { ModelThumbnail } from './ModelThumbnail';

export interface InlinePartCardProps {
  id: string;
  name: string;
  thumbnailUrl?: string;
  status: 'analyzing' | 'ready' | 'error';
  boundingBox?: [number, number, number];
  
  // Configuration
  materialId: string;
  materials: Array<{ id: string; name: string; color: string }>;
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
}: InlinePartCardProps) {
  const [isAdding, setIsAdding] = useState(false);

  const handleAddToCart = async () => {
    setIsAdding(true);
    await onAddToCart();
    setTimeout(() => setIsAdding(false), 600);
  };

  const isReady = status === 'ready' && unitPrice !== undefined;

  return (
    <div className="bg-[#1a1a1a] rounded-xl border border-[#333] overflow-hidden hover:shadow-lg transition-shadow">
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
      <div className="p-4 space-y-4">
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
                      'w-8 h-8 rounded-full border-2 transition-all',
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
                  className="w-8 h-8 rounded-lg border border-[#333] flex items-center justify-center hover:bg-[#222] disabled:opacity-50 disabled:cursor-not-allowed text-white"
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
                  className="flex-1 px-3 py-2 text-center border border-[#333] rounded-lg bg-[#111] text-white focus:outline-none focus:ring-2 focus:ring-primary"
                />
                <button
                  onClick={() => onConfigChange({ quantity: quantity + 1 })}
                  className="w-8 h-8 rounded-lg border border-[#333] flex items-center justify-center hover:bg-[#222] text-white"
                >
                  +
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Price and Add to Cart */}
        {isReady && (
          <div className="pt-3 border-t border-[#333]">
            <div className="flex items-center justify-between mb-3">
              <span className="text-sm text-gray-400">Total</span>
              <span className="text-xl font-bold text-white">
                ₹{totalPrice?.toLocaleString('en-IN') || 0}
              </span>
            </div>
            <button
              onClick={handleAddToCart}
              disabled={isAdding}
              className={cn(
                'w-full py-2.5 rounded-lg font-medium transition-all flex items-center justify-center gap-2',
                isAdding
                  ? 'bg-green-600 text-white'
                  : 'bg-primary text-primary-foreground hover:opacity-90'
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
        )}
      </div>
    </div>
  );
}
