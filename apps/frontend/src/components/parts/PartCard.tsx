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
    <div className="bg-card border border-border rounded-xl shadow-card overflow-hidden transition-all duration-300">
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
              <span className={cn('w-2 h-2 rounded-full shrink-0 shadow-sm', statusColors[item.status])} />
              
              {/* Part Name */}
              <button 
                onClick={onOpenDrawer}
                className="font-medium text-foreground hover:text-primary transition-colors cursor-pointer"
              >
                {item.name} <span className="text-muted-foreground">(Rev {item.revision})</span>
              </button>

              {/* Exists in Library Badge */}
              {item.existsInLibrary && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-secondary text-xs text-muted-foreground border border-border/50">
                  Exists in library
                  <Lock className="h-3 w-3" />
                </span>
              )}
            </div>

            {/* Row 2: Technology + Material + Dimensions */}
            <div className="flex items-center gap-3 mt-1.5 text-sm text-muted-foreground flex-wrap">
              <span className="flex items-center gap-1">
                <Settings2 className="h-3.5 w-3.5" />
                {item.technology}
              </span>
              <span className="flex items-center gap-1">
                <span className="text-muted-foreground">◈</span>
                {item.material}
              </span>
              <span className="flex items-center gap-1">
                <span className="text-muted-foreground">⌐</span>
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
              <div className="flex items-center bg-secondary rounded-lg border border-border/50 shadow-sm">
                <button
                  onClick={handleQuantityDecrement}
                  disabled={item.quantity <= 1}
                  className="w-9 h-8 flex items-center justify-center text-muted-foreground hover:text-foreground disabled:opacity-50 disabled:cursor-not-allowed transition-colors font-semibold"
                >
                  <Minus className="h-4 w-4" />
                </button>
                <span className="w-10 text-center text-foreground font-medium">
                  {item.quantity}
                </span>
                <button
                  onClick={handleQuantityIncrement}
                  className="w-9 h-8 flex items-center justify-center text-muted-foreground hover:text-foreground transition-colors font-semibold"
                >
                  <Plus className="h-4 w-4" />
                </button>
              </div>
            </div>
          </div>

          {/* Price Section */}
          <div className="text-right shrink-0">
            <div className="flex items-center gap-2 justify-end">
              <span className="text-xl font-bold text-foreground font-mono">
                ₹{item.totalPrice.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
              </span>
              <button 
                className="p-1.5 rounded hover:bg-secondary transition-colors text-muted-foreground hover:text-foreground"
                title="Price Calculator"
              >
                <Calculator className="h-4 w-4" />
              </button>
            </div>
            <p className="text-sm text-muted-foreground mt-0.5 font-medium">
              ₹{item.unitPrice.toLocaleString('en-IN', { minimumFractionDigits: 2 })} / per part
            </p>
          </div>
        </div>
      </div>

      {/* Comments Section */}
      <button
        onClick={onCommentsToggle}
        className="w-full px-4 py-3 flex items-center justify-between border-t border-border hover:bg-secondary/40 transition-colors"
      >
        <div className="flex items-center gap-2 text-muted-foreground">
          <MessageCircle className="h-4 w-4" />
          <span className="text-sm font-medium">Comments</span>
        </div>
        {commentsExpanded ? (
          <ChevronUp className="h-4 w-4 text-muted-foreground" />
        ) : (
          <ChevronDown className="h-4 w-4 text-muted-foreground" />
        )}
      </button>

      {/* Expanded Comments */}
      {commentsExpanded && (
        <div className="px-4 pb-4 border-t border-border bg-secondary/20">
          <textarea
            placeholder="Add a comment..."
            className="w-full mt-3 p-3 bg-secondary/80 rounded-lg text-sm text-foreground placeholder:text-muted-foreground border border-border outline-none resize-none focus:ring-2 focus:ring-primary/20"
            rows={2}
          />
        </div>
      )}
    </div>
  );
}
