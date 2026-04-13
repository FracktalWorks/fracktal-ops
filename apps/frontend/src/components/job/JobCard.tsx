import { useState } from 'react';
import { cn } from '@/lib/utils';
import type { JobItem } from '@/types/job';
import { mockMaterials } from '@/lib/mockData';
import { 
  Box, 
  Settings2, 
  Trash2, 
  Check, 
  Loader2, 
  AlertCircle,
  ChevronRight,
  Package
} from 'lucide-react';

interface JobCardProps {
  item: JobItem;
  onConfigure: (itemId: string) => void;
  onRemove: (itemId: string) => void;
  isSelected?: boolean;
  onSelect?: (itemId: string) => void;
}

const statusConfig = {
  uploading: { icon: Loader2, label: 'Uploading...', color: 'text-muted-foreground', animate: true },
  uploaded: { icon: Check, label: 'Uploaded', color: 'text-blue-500', animate: false },
  analyzing: { icon: Loader2, label: 'Analyzing...', color: 'text-amber-500', animate: true },
  configured: { icon: Check, label: 'Configured', color: 'text-emerald-500', animate: false },
  slicing: { icon: Loader2, label: 'Slicing...', color: 'text-purple-500', animate: true },
  priced: { icon: Check, label: 'Ready', color: 'text-success', animate: false },
  error: { icon: AlertCircle, label: 'Error', color: 'text-destructive', animate: false },
};

export function JobCard({ item, onConfigure, onRemove, isSelected, onSelect }: JobCardProps) {
  const status = statusConfig[item.status];
  const StatusIcon = status.icon;
  const material = item.config.materialId 
    ? mockMaterials.find(m => m.id === item.config.materialId) 
    : null;

  // Format volume
  const volumeCm3 = item.file.volumeMm3 
    ? (item.file.volumeMm3 / 1000).toFixed(1) 
    : '—';

  // Format dimensions
  const dims = item.file.boundingBox
    ? item.file.boundingBox.map(d => d.toFixed(0)).join(' × ')
    : '— × — × —';

  return (
    <div 
      className={cn(
        'card-industrial p-4 transition-all duration-200 group',
        isSelected && 'ring-2 ring-primary border-primary',
        'hover:border-primary/50'
      )}
    >
      {/* Header with checkbox and status */}
      <div className="flex items-start gap-3">
        {/* Thumbnail placeholder */}
        <div className="relative shrink-0">
          <div className="h-20 w-20 rounded-lg bg-muted flex items-center justify-center overflow-hidden">
            <Box className="h-8 w-8 text-muted-foreground" />
          </div>
          {/* Status badge */}
          <div className={cn(
            'absolute -bottom-1 -right-1 flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-medium bg-background border',
            status.color
          )}>
            <StatusIcon className={cn('h-3 w-3', status.animate && 'animate-spin')} />
          </div>
        </div>

        {/* File info */}
        <div className="flex-1 min-w-0">
          <p className="font-mono text-sm font-medium text-foreground truncate">
            {item.file.name}
          </p>
          <div className="mt-1 space-y-0.5 text-xs text-muted-foreground">
            <p>Volume: <span className="font-mono text-foreground">{volumeCm3} cm³</span></p>
            <p>Dims: <span className="font-mono text-foreground">{dims} mm</span></p>
          </div>
        </div>

        {/* Actions */}
        <div className="flex flex-col gap-1">
          {onSelect && (
            <button
              onClick={() => onSelect(item.id)}
              className={cn(
                'h-5 w-5 rounded border-2 flex items-center justify-center transition-colors',
                isSelected 
                  ? 'bg-primary border-primary text-primary-foreground' 
                  : 'border-muted-foreground/30 hover:border-primary'
              )}
            >
              {isSelected && <Check className="h-3 w-3" />}
            </button>
          )}
        </div>
      </div>

      {/* Configuration summary */}
      <div className="mt-3 pt-3 border-t border-border">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            {material ? (
              <div className="flex items-center gap-1.5">
                <div 
                  className="h-3 w-3 rounded-full ring-1 ring-background"
                  style={{ backgroundColor: material.color }}
                />
                <span className="text-xs font-medium text-foreground">{material.name}</span>
              </div>
            ) : (
              <span className="text-xs text-muted-foreground">No material selected</span>
            )}
            <span className="text-muted-foreground">•</span>
            <span className="text-xs text-muted-foreground">
              Qty: <span className="font-mono text-foreground">{item.config.quantity}</span>
            </span>
          </div>

          {/* Price */}
          {item.pricing ? (
            <span className="font-mono font-semibold text-foreground">
              ₹{item.pricing.totalPrice.toFixed(0)}
            </span>
          ) : (
            <span className="text-xs text-muted-foreground">—</span>
          )}
        </div>
      </div>

      {/* Action buttons */}
      <div className="mt-3 flex gap-2">
        <button
          onClick={() => onConfigure(item.id)}
          className="flex-1 btn-secondary text-xs py-2 group/btn"
        >
          <Settings2 className="h-3.5 w-3.5" />
          Configure
          <ChevronRight className="h-3.5 w-3.5 opacity-0 -ml-1 group-hover/btn:opacity-100 group-hover/btn:ml-0 transition-all" />
        </button>
        <button
          onClick={() => onRemove(item.id)}
          className="flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors"
        >
          <Trash2 className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}

// Compact version for cart/list views
export function JobCardCompact({ item, onRemove }: { item: JobItem; onRemove?: (id: string) => void }) {
  const material = item.config.materialId 
    ? mockMaterials.find(m => m.id === item.config.materialId) 
    : null;

  return (
    <div className="flex items-center gap-4 p-3 rounded-lg bg-muted/30 group">
      <div className="h-12 w-12 rounded-lg bg-muted flex items-center justify-center shrink-0">
        <Package className="h-5 w-5 text-muted-foreground" />
      </div>
      
      <div className="flex-1 min-w-0">
        <p className="font-mono text-sm font-medium text-foreground truncate">
          {item.file.name}
        </p>
        <div className="flex items-center gap-2 mt-0.5 text-xs text-muted-foreground">
          {material && (
            <>
              <div 
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: material.color }}
              />
              <span>{material.name}</span>
              <span>•</span>
            </>
          )}
          <span>Qty: {item.config.quantity}</span>
        </div>
      </div>

      <div className="text-right">
        {item.pricing ? (
          <p className="font-mono font-semibold text-foreground">
            ₹{item.pricing.totalPrice.toFixed(0)}
          </p>
        ) : (
          <p className="text-sm text-muted-foreground">—</p>
        )}
        {item.pricing && (
          <p className="text-xs text-muted-foreground">
            ₹{item.pricing.unitPrice.toFixed(0)}/unit
          </p>
        )}
      </div>

      {onRemove && (
        <button
          onClick={() => onRemove(item.id)}
          className="opacity-0 group-hover:opacity-100 flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-all"
        >
          <Trash2 className="h-4 w-4" />
        </button>
      )}
    </div>
  );
}
