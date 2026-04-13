import { 
  MessageCircle, 
  ChevronDown, 
  ChevronUp,
  Minus, 
  Plus, 
  Lock,
  Calculator,
  Settings2,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { UnitsSelect, formatDimensions, type UnitType } from './UnitsSelect';
import { ModelThumbnail } from './ModelThumbnail';

export interface PartCardItem {
  id: string;
  name: string;
  revision: number;
  thumbnailUrl?: string;
  status: 'ready' | 'processing' | 'error';
  existsInLibrary: boolean;
  technology: string;
  material: string;
  boundingBox: [number, number, number]; // in mm
  quantity: number;
  unitPrice: number;
  totalPrice: number;
}

interface PartCardProps {
  item: PartCardItem;
  units: UnitType;
  onUnitsChange: (units: UnitType) => void;
  onQuantityChange: (quantity: number) => void;
  onOpenDrawer: () => void;
  onCommentsToggle?: () => void;
  commentsExpanded?: boolean;
}

const statusColors = {
  ready: 'bg-emerald-500',
  processing: 'bg-amber-500',
  error: 'bg-red-500',
};

export function PartCard({
  item,
  units,
  onUnitsChange,
  onQuantityChange,
  onOpenDrawer,
  onCommentsToggle,
  commentsExpanded = false,
}: PartCardProps) {
  const handleQuantityDecrement = () => {
    if (item.quantity > 1) {
      onQuantityChange(item.quantity - 1);
    }
  };

  const handleQuantityIncrement = () => {
    onQuantityChange(item.quantity + 1);
  };

  return (
    <div className="bg-[#1a1a1a] rounded-xl overflow-hidden">
      {/* Main Card Content */}
      <div className="p-4">
        <div className="flex items-start gap-4">
          {/* Thumbnail - 3D Model Preview */}
          <ModelThumbnail
            modelUrl={item.thumbnailUrl}
            onClick={onOpenDrawer}
          />

          {/* Info Section */}
          <div className="flex-1 min-w-0">
            {/* Row 1: Name + Status + Library Badge */}
            <div className="flex items-center gap-2 flex-wrap">
              {/* Status Dot */}
              <span className={cn('w-2 h-2 rounded-full shrink-0', statusColors[item.status])} />
              
              {/* Part Name */}
              <button 
                onClick={onOpenDrawer}
                className="font-medium text-white hover:text-gray-300 transition-colors cursor-pointer"
              >
                {item.name} <span className="text-gray-400">(Rev {item.revision})</span>
              </button>

              {/* Exists in Library Badge */}
              {item.existsInLibrary && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-[#333] text-xs text-gray-400">
                  Exists in library
                  <Lock className="h-3 w-3" />
                </span>
              )}
            </div>

            {/* Row 2: Technology + Material + Dimensions */}
            <div className="flex items-center gap-3 mt-1.5 text-sm text-gray-400 flex-wrap">
              <span className="flex items-center gap-1">
                <Settings2 className="h-3.5 w-3.5" />
                {item.technology}
              </span>
              <span className="flex items-center gap-1">
                <span className="text-gray-500">◈</span>
                {item.material}
              </span>
              <span className="flex items-center gap-1">
                <span className="text-gray-500">⌐</span>
                {formatDimensions(item.boundingBox, units)}
              </span>
            </div>

            {/* Row 3: Units Dropdown + Quantity Controls */}
            <div className="flex items-center gap-3 mt-3">
              {/* Units Dropdown */}
              <UnitsSelect 
                value={units} 
                onChange={onUnitsChange}
              />

              {/* Quantity Controls */}
              <div className="flex items-center bg-[#2a2a2a] rounded-md">
                <button
                  onClick={handleQuantityDecrement}
                  disabled={item.quantity <= 1}
                  className="w-9 h-8 flex items-center justify-center text-gray-400 hover:text-white disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                >
                  <Minus className="h-4 w-4" />
                </button>
                <span className="w-10 text-center text-white font-medium">
                  {item.quantity}
                </span>
                <button
                  onClick={handleQuantityIncrement}
                  className="w-9 h-8 flex items-center justify-center text-gray-400 hover:text-white transition-colors"
                >
                  <Plus className="h-4 w-4" />
                </button>
              </div>
            </div>
          </div>

          {/* Price Section */}
          <div className="text-right shrink-0">
            <div className="flex items-center gap-2">
              <span className="text-xl font-bold text-white">
                ₹{item.totalPrice.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
              </span>
              <button 
                className="p-1.5 rounded hover:bg-[#333] transition-colors text-gray-400"
                title="Price Calculator"
              >
                <Calculator className="h-4 w-4" />
              </button>
            </div>
            <p className="text-sm text-gray-500 mt-0.5">
              ₹{item.unitPrice.toLocaleString('en-IN', { minimumFractionDigits: 2 })} / per part
            </p>
          </div>
        </div>
      </div>

      {/* Comments Section */}
      <button
        onClick={onCommentsToggle}
        className="w-full px-4 py-3 flex items-center justify-between border-t border-[#2a2a2a] hover:bg-[#1e1e1e] transition-colors"
      >
        <div className="flex items-center gap-2 text-gray-400">
          <MessageCircle className="h-4 w-4" />
          <span className="text-sm">Comments</span>
        </div>
        {commentsExpanded ? (
          <ChevronUp className="h-4 w-4 text-gray-500" />
        ) : (
          <ChevronDown className="h-4 w-4 text-gray-500" />
        )}
      </button>

      {/* Expanded Comments */}
      {commentsExpanded && (
        <div className="px-4 pb-4 border-t border-[#2a2a2a]">
          <textarea
            placeholder="Add a comment..."
            className="w-full mt-3 p-3 bg-[#222] rounded-lg text-sm text-white placeholder-gray-500 border-0 outline-none resize-none focus:ring-1 focus:ring-white/20"
            rows={2}
          />
        </div>
      )}
    </div>
  );
}
