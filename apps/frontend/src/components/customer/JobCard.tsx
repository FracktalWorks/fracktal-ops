import type { JobItem } from '@/types/customer';
import { formatINR } from '@/lib/money';
import { cn } from '@/lib/utils';
import {
  Package,
  Settings,
  Trash2,
  Check,
  Loader2,
  Clock,
} from 'lucide-react';
import { useCustomerJobStore } from '@/store/customerJobStore';

interface JobCardProps {
  item: JobItem;
  onConfigure: (itemId: string) => void;
  isSelected?: boolean;
  onSelect?: (itemId: string) => void;
  compact?: boolean;
}

export function JobCard({
  item,
  onConfigure,
  isSelected = false,
  onSelect,
  compact = false,
}: JobCardProps) {
  const { removeFileFromJob } = useCustomerJobStore();
  
  const hasPricing = !!item.pricing;
  const volumeCm3 = item.file.volumeMm3 / 1000;

  if (compact) {
    return (
      <div className="flex items-center gap-3 p-3 rounded-lg bg-muted/30">
        <div className="h-10 w-10 rounded-lg bg-muted flex items-center justify-center shrink-0">
          <Package className="h-4 w-4 text-muted-foreground" />
        </div>
        <div className="flex-1 min-w-0">
          <p className="font-mono text-sm font-medium text-foreground truncate">
            {item.file.name}
          </p>
          <p className="text-xs text-muted-foreground">
            Qty: {item.config.quantity}
          </p>
        </div>
        {item.pricing && (
          <p className="font-mono font-semibold text-foreground">
            {formatINR(item.pricing.totalPrice, false)}
          </p>
        )}
      </div>
    );
  }

  return (
    <div
      className={cn(
        'card-industrial overflow-hidden transition-all duration-200',
        isSelected && 'ring-2 ring-primary',
        onSelect && hasPricing && 'cursor-pointer hover:border-primary/50'
      )}
      onClick={() => onSelect && hasPricing && onSelect(item.id)}
    >
      {/* Selection indicator */}
      {onSelect && hasPricing && (
        <div
          className={cn(
            'absolute top-3 right-3 h-6 w-6 rounded-full border-2 flex items-center justify-center transition-all z-10',
            isSelected
              ? 'bg-primary border-primary text-primary-foreground'
              : 'border-muted-foreground/30 bg-background'
          )}
        >
          {isSelected && <Check className="h-3 w-3" />}
        </div>
      )}

      {/* Thumbnail */}
      <div className="h-32 bg-gradient-to-br from-muted to-muted/50 flex items-center justify-center relative">
        <Package className="h-12 w-12 text-muted-foreground/50" />
        
        {/* Status badge */}
        <div
          className={cn(
            'absolute top-3 left-3 px-2 py-1 rounded-full text-[10px] font-medium flex items-center gap-1',
            hasPricing
              ? 'bg-success/10 text-success'
              : 'bg-amber-500/10 text-amber-700 dark:text-amber-400'
          )}
        >
          {hasPricing ? (
            <>
              <Check className="h-3 w-3" />
              Priced
            </>
          ) : (
            <>
              <Clock className="h-3 w-3" />
              Pending
            </>
          )}
        </div>
      </div>

      {/* Content */}
      <div className="p-4 space-y-3">
        {/* File name */}
        <div>
          <p className="font-mono text-sm font-medium text-foreground truncate">
            {item.file.name}
          </p>
          <p className="text-xs text-muted-foreground mt-0.5">
            {volumeCm3.toFixed(1)} cm³ • {item.file.boundingBox.map((d) => d.toFixed(0)).join(' × ')} mm
          </p>
        </div>

        {/* Config summary */}
        <div className="flex flex-wrap gap-1.5">
          <span className="px-2 py-0.5 rounded bg-muted text-xs text-muted-foreground">
            {item.config.color}
          </span>
          <span className="px-2 py-0.5 rounded bg-muted text-xs text-muted-foreground">
            {item.config.infillPercent}% infill
          </span>
          <span className="px-2 py-0.5 rounded bg-muted text-xs text-muted-foreground">
            Qty: {item.config.quantity}
          </span>
        </div>

        {/* Pricing */}
        {item.pricing ? (
          <div className="flex items-center justify-between pt-2 border-t border-border">
            <div>
              <p className="text-xs text-muted-foreground">
                {formatINR(item.pricing.unitPrice, false)}/unit
              </p>
              <p className="font-mono font-bold text-lg text-foreground">
                {formatINR(item.pricing.totalPrice, false)}
              </p>
            </div>
            <div className="text-right">
              <p className="text-xs text-muted-foreground">Est. delivery</p>
              <p className="text-sm font-medium text-foreground">
                {item.pricing.estimatedDays} days
              </p>
            </div>
          </div>
        ) : (
          <div className="flex items-center justify-center py-3 text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin mr-2" />
            <span className="text-sm">Calculating...</span>
          </div>
        )}

        {/* Actions */}
        <div className="flex gap-2 pt-2">
          <button
            onClick={(e) => {
              e.stopPropagation();
              onConfigure(item.id);
            }}
            className="btn-secondary flex-1 text-sm"
          >
            <Settings className="h-4 w-4" />
            Configure
          </button>
          <button
            onClick={(e) => {
              e.stopPropagation();
              removeFileFromJob(item.id);
            }}
            className="btn-secondary text-sm px-3 text-muted-foreground hover:text-destructive hover:border-destructive"
          >
            <Trash2 className="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>
  );
}
