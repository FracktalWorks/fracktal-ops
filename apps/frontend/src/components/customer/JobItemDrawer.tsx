import { useState, useEffect } from 'react';
import type { JobItem, JobItemConfig } from '@/types/customer';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useAdminStore } from '@/store/adminStore';
import { cn } from '@/lib/utils';
import {
  X,
  Package,
  Palette,
  Layers,
  Target,
  Hash,
  ShoppingCart,
  Save,
  Loader2,
} from 'lucide-react';

interface JobItemDrawerProps {
  item: JobItem | null;
  isOpen: boolean;
  onClose: () => void;
}

export function JobItemDrawer({ item, isOpen, onClose }: JobItemDrawerProps) {
  const { updateItemConfig, calculateItemPricing, addToCart } = useCustomerJobStore();
  const { materials, infillOptions, precisionOptions } = useAdminStore();
  
  const [config, setConfig] = useState<JobItemConfig>({
    materialId: '1',
    color: 'White',
    infillPercent: 20,
<<<<<<< HEAD
    infillOptionId: null,
    precisionId: '2',
    precisionOptionId: null,
    quantity: 1,
    applicationCategoryId: null,
    subApplicationId: null,
    selectedProcessKey: null,
=======
    precisionId: '2',
    quantity: 1,
>>>>>>> 0e844a61 (first commit)
  });
  const [isSaving, setIsSaving] = useState(false);

  // Sync config when item changes
  useEffect(() => {
    if (item) {
      setConfig(item.config);
    }
  }, [item]);

  const selectedMaterial = materials.find((m) => m.id === config.materialId);
  const availableColors = selectedMaterial?.colors || ['White'];

  const handleSave = async () => {
    if (!item) return;
    
    setIsSaving(true);
    updateItemConfig(item.id, config);
    
    // Recalculate pricing
    await new Promise((resolve) => setTimeout(resolve, 500));
    calculateItemPricing(item.id);
    
    setIsSaving(false);
    onClose();
  };

  const handleAddToCart = async () => {
    if (!item) return;
    
    setIsSaving(true);
    updateItemConfig(item.id, config);
    
    await new Promise((resolve) => setTimeout(resolve, 500));
    calculateItemPricing(item.id);
    
    // Add to cart
    addToCart([item.id]);
    
    setIsSaving(false);
    onClose();
  };

  if (!item) return null;

  return (
    <>
      {/* Backdrop */}
      <div
        className={cn(
          'fixed inset-0 bg-black/50 z-40 transition-opacity duration-300',
          isOpen ? 'opacity-100' : 'opacity-0 pointer-events-none'
        )}
        onClick={onClose}
      />

      {/* Drawer */}
      <div
        className={cn(
          'fixed right-0 top-0 h-full w-full max-w-md bg-card border-l border-border z-50 transition-transform duration-300 ease-out overflow-y-auto',
          isOpen ? 'translate-x-0' : 'translate-x-full'
        )}
      >
        {/* Header */}
        <div className="sticky top-0 bg-card border-b border-border p-4 flex items-center justify-between z-10">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-lg bg-primary/10 flex items-center justify-center">
              <Package className="h-5 w-5 text-primary" />
            </div>
            <div>
              <h2 className="font-semibold text-foreground">Configure Part</h2>
              <p className="text-xs text-muted-foreground font-mono truncate max-w-[200px]">
                {item.file.name}
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-2 rounded-lg hover:bg-muted transition-colors"
          >
            <X className="h-5 w-5 text-muted-foreground" />
          </button>
        </div>

        {/* Content */}
        <div className="p-4 space-y-6">
          {/* File info */}
          <div className="p-3 rounded-lg bg-muted/30 space-y-2">
            <div className="flex justify-between text-sm">
              <span className="text-muted-foreground">Volume</span>
              <span className="font-mono text-foreground">
                {(item.file.volumeMm3 / 1000).toFixed(1)} cm³
              </span>
            </div>
            <div className="flex justify-between text-sm">
              <span className="text-muted-foreground">Dimensions</span>
              <span className="font-mono text-foreground">
                {item.file.boundingBox.map((d) => d.toFixed(0)).join(' × ')} mm
              </span>
            </div>
          </div>

          {/* Material Selector */}
          <div className="space-y-2">
            <label className="text-sm font-medium text-foreground flex items-center gap-2">
              <Layers className="h-4 w-4 text-primary" />
              Material
            </label>
            <div className="grid grid-cols-2 gap-2">
              {materials.map((material) => (
                <button
                  key={material.id}
                  onClick={() => {
                    setConfig({
                      ...config,
                      materialId: material.id,
                      color: material.colors[0],
                    });
                  }}
                  className={cn(
                    'p-3 rounded-lg border text-left transition-all',
                    config.materialId === material.id
                      ? 'border-primary bg-primary/10'
                      : 'border-border hover:border-primary/50'
                  )}
                >
                  <p className="font-medium text-foreground">{material.name}</p>
                  <p className="text-xs text-muted-foreground">
                    ₹{material.pricePerGram}/g
                  </p>
                </button>
              ))}
            </div>
          </div>

          {/* Color Selector */}
          <div className="space-y-2">
            <label className="text-sm font-medium text-foreground flex items-center gap-2">
              <Palette className="h-4 w-4 text-primary" />
              Color
            </label>
            <div className="flex flex-wrap gap-2">
              {availableColors.map((color) => (
                <button
                  key={color}
                  onClick={() => setConfig({ ...config, color })}
                  className={cn(
                    'px-3 py-1.5 rounded-full border text-sm transition-all',
                    config.color === color
                      ? 'border-primary bg-primary/10 text-foreground'
                      : 'border-border text-muted-foreground hover:border-primary/50'
                  )}
                >
                  {color}
                </button>
              ))}
            </div>
          </div>

          {/* Infill Selector */}
          <div className="space-y-2">
            <label className="text-sm font-medium text-foreground flex items-center gap-2">
              <Layers className="h-4 w-4 text-primary" />
              Infill
            </label>
            <div className="space-y-2">
              {infillOptions.map((option) => (
                <button
                  key={option.id}
                  onClick={() =>
                    setConfig({ ...config, infillPercent: option.percent })
                  }
                  className={cn(
                    'w-full p-3 rounded-lg border text-left transition-all',
                    config.infillPercent === option.percent
                      ? 'border-primary bg-primary/10'
                      : 'border-border hover:border-primary/50'
                  )}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-foreground">
                      {option.name}
                    </span>
                    <span className="text-sm text-muted-foreground">
                      {option.percent}%
                    </span>
                  </div>
                  {option.description && (
                    <p className="text-xs text-muted-foreground mt-0.5">
                      {option.description}
                    </p>
                  )}
                </button>
              ))}
            </div>
          </div>

          {/* Precision Selector */}
          <div className="space-y-2">
            <label className="text-sm font-medium text-foreground flex items-center gap-2">
              <Target className="h-4 w-4 text-primary" />
              Precision
            </label>
            <div className="space-y-2">
              {precisionOptions.map((option) => (
                <button
                  key={option.id}
                  onClick={() => setConfig({ ...config, precisionId: option.id })}
                  className={cn(
                    'w-full p-3 rounded-lg border text-left transition-all',
                    config.precisionId === option.id
                      ? 'border-primary bg-primary/10'
                      : 'border-border hover:border-primary/50'
                  )}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-foreground">
                      {option.name}
                    </span>
                    <span className="text-sm text-muted-foreground">
                      {option.layerHeight}mm layer
                    </span>
                  </div>
                  {option.description && (
                    <p className="text-xs text-muted-foreground mt-0.5">
                      {option.description}
                    </p>
                  )}
                </button>
              ))}
            </div>
          </div>

          {/* Quantity */}
          <div className="space-y-2">
            <label className="text-sm font-medium text-foreground flex items-center gap-2">
              <Hash className="h-4 w-4 text-primary" />
              Quantity
            </label>
            <div className="flex items-center gap-3">
              <button
                onClick={() =>
                  setConfig({
                    ...config,
                    quantity: Math.max(1, config.quantity - 1),
                  })
                }
                disabled={config.quantity <= 1}
                className="h-10 w-10 rounded-lg border border-border flex items-center justify-center text-foreground hover:bg-muted disabled:opacity-50 transition-colors"
              >
                -
              </button>
              <input
                type="number"
                value={config.quantity}
                onChange={(e) =>
                  setConfig({
                    ...config,
                    quantity: Math.max(1, parseInt(e.target.value) || 1),
                  })
                }
                className="input-field w-20 text-center font-mono"
                min={1}
              />
              <button
                onClick={() =>
                  setConfig({ ...config, quantity: config.quantity + 1 })
                }
                className="h-10 w-10 rounded-lg border border-border flex items-center justify-center text-foreground hover:bg-muted transition-colors"
              >
                +
              </button>
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="sticky bottom-0 bg-card border-t border-border p-4 space-y-3">
          <button
            onClick={handleSave}
            disabled={isSaving}
            className="w-full btn-secondary"
          >
            {isSaving ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Saving...
              </>
            ) : (
              <>
                <Save className="h-4 w-4" />
                Save Configuration
              </>
            )}
          </button>
          <button
            onClick={handleAddToCart}
            disabled={isSaving}
            className="w-full btn-primary"
          >
            {isSaving ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Adding...
              </>
            ) : (
              <>
                <ShoppingCart className="h-4 w-4" />
                Add to Cart
              </>
            )}
          </button>
        </div>
      </div>
    </>
  );
}
