import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { MainLayout } from '@/components/layout/MainLayout';
import { JobCard } from '@/components/job/JobCard';
import { JobItemDrawer } from '@/components/job/JobItemDrawer';
import { useJobStore } from '@/store/jobStore';
import type { JobItem, JobItemConfig } from '@/types/job';
import { 
  Package, 
  Plus, 
  ShoppingCart, 
  ArrowRight,
  CheckCircle,
  Loader2,
  AlertCircle
} from 'lucide-react';

export default function JobPage() {
  const navigate = useNavigate();
  const { 
    currentJob, 
    updateItemConfig, 
    calculateItemPricing,
    removeItemFromJob,
    addToCart 
  } = useJobStore();
  
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [selectedItems, setSelectedItems] = useState<Set<string>>(new Set());
  const [isDrawerOpen, setIsDrawerOpen] = useState(false);

  // Redirect if no job
  useEffect(() => {
    if (!currentJob || currentJob.items.length === 0) {
      navigate('/upload');
    }
  }, [currentJob, navigate]);

  // Auto-calculate pricing when item is configured
  const handleSaveConfig = (itemId: string, config: Partial<JobItemConfig>) => {
    updateItemConfig(itemId, config);
    // Simulate pricing calculation
    setTimeout(() => {
      calculateItemPricing(itemId);
    }, 500);
  };

  const handleConfigure = (itemId: string) => {
    setSelectedItemId(itemId);
    setIsDrawerOpen(true);
  };

  const handleRemove = (itemId: string) => {
    removeItemFromJob(itemId);
    selectedItems.delete(itemId);
    setSelectedItems(new Set(selectedItems));
  };

  const toggleSelect = (itemId: string) => {
    const newSelected = new Set(selectedItems);
    if (newSelected.has(itemId)) {
      newSelected.delete(itemId);
    } else {
      newSelected.add(itemId);
    }
    setSelectedItems(newSelected);
  };

  const selectAll = () => {
    if (!currentJob) return;
    const pricedItems = currentJob.items.filter(item => item.pricing);
    if (selectedItems.size === pricedItems.length) {
      setSelectedItems(new Set());
    } else {
      setSelectedItems(new Set(pricedItems.map(item => item.id)));
    }
  };

  const handleAddToCart = () => {
    if (selectedItems.size === 0) return;
    addToCart(Array.from(selectedItems));
    navigate('/checkout');
  };

  const selectedItem = currentJob?.items.find(item => item.id === selectedItemId) || null;
  
  // Stats
  const totalItems = currentJob?.items.length || 0;
  const configuredItems = currentJob?.items.filter(item => item.status === 'configured' || item.status === 'priced').length || 0;
  const pricedItems = currentJob?.items.filter(item => item.pricing).length || 0;
  const totalPrice = currentJob?.items
    .filter(item => item.pricing)
    .reduce((sum, item) => sum + item.pricing!.totalPrice, 0) || 0;

  if (!currentJob) return null;

  return (
    <MainLayout>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div className="animate-fade-in">
            <div className="flex items-center gap-3 mb-1">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
                <Package className="h-5 w-5 text-primary" />
              </div>
              <h1 className="text-3xl font-bold text-foreground">Your Job</h1>
            </div>
            <p className="text-muted-foreground ml-[52px]">
              Configure each part to get pricing
            </p>
          </div>

          <div className="flex items-center gap-3">
            <button
              onClick={() => navigate('/upload')}
              className="btn-secondary"
            >
              <Plus className="h-4 w-4" />
              Add More Files
            </button>
            {pricedItems > 0 && (
              <button
                onClick={handleAddToCart}
                disabled={selectedItems.size === 0}
                className="btn-primary group"
              >
                <ShoppingCart className="h-4 w-4" />
                Add to Cart ({selectedItems.size})
                <ArrowRight className="h-4 w-4 opacity-0 -ml-2 group-hover:opacity-100 group-hover:ml-0 transition-all" />
              </button>
            )}
          </div>
        </div>

        {/* Progress bar */}
        <div className="card-industrial p-4">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm text-muted-foreground">
              {pricedItems} of {totalItems} items priced
            </span>
            {totalPrice > 0 && (
              <span className="font-mono font-semibold text-foreground">
                Est. Total: ₹{totalPrice.toFixed(0)}
              </span>
            )}
          </div>
          <div className="h-2 bg-muted rounded-full overflow-hidden">
            <div 
              className="h-full bg-primary transition-all duration-500"
              style={{ width: `${(pricedItems / totalItems) * 100}%` }}
            />
          </div>
        </div>

        {/* Selection controls */}
        {pricedItems > 0 && (
          <div className="flex items-center justify-between">
            <button
              onClick={selectAll}
              className="text-sm text-primary hover:underline"
            >
              {selectedItems.size === pricedItems ? 'Deselect All' : 'Select All Priced Items'}
            </button>
            <div className="flex items-center gap-4 text-sm text-muted-foreground">
              <div className="flex items-center gap-1.5">
                <div className="h-2 w-2 rounded-full bg-success" />
                <span>Priced ({pricedItems})</span>
              </div>
              <div className="flex items-center gap-1.5">
                <div className="h-2 w-2 rounded-full bg-amber-500" />
                <span>Pending ({totalItems - pricedItems})</span>
              </div>
            </div>
          </div>
        )}

        {/* Job Cards Grid */}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {currentJob.items.map((item, index) => (
            <div 
              key={item.id} 
              className="animate-fade-in"
              style={{ animationDelay: `${index * 50}ms` }}
            >
              <JobCard
                item={item}
                onConfigure={handleConfigure}
                onRemove={handleRemove}
                isSelected={selectedItems.has(item.id)}
                onSelect={item.pricing ? toggleSelect : undefined}
              />
            </div>
          ))}
        </div>

        {/* Empty state */}
        {currentJob.items.length === 0 && (
          <div className="text-center py-16">
            <div className="mx-auto h-16 w-16 rounded-2xl bg-muted flex items-center justify-center mb-4">
              <Package className="h-8 w-8 text-muted-foreground" />
            </div>
            <h3 className="text-lg font-semibold text-foreground">No parts yet</h3>
            <p className="text-muted-foreground mt-1">Upload some 3D files to get started</p>
            <button
              onClick={() => navigate('/upload')}
              className="btn-primary mt-4"
            >
              <Plus className="h-4 w-4" />
              Upload Files
            </button>
          </div>
        )}

        {/* Quick summary footer */}
        {selectedItems.size > 0 && (
          <div className="fixed bottom-0 left-64 right-0 p-4 bg-card/95 backdrop-blur border-t border-border animate-fade-in">
            <div className="max-w-7xl mx-auto flex items-center justify-between">
              <div>
                <p className="text-sm text-muted-foreground">
                  {selectedItems.size} item{selectedItems.size > 1 ? 's' : ''} selected
                </p>
                <p className="font-mono font-semibold text-lg text-foreground">
                  ₹{currentJob.items
                    .filter(item => selectedItems.has(item.id) && item.pricing)
                    .reduce((sum, item) => sum + item.pricing!.totalPrice, 0)
                    .toFixed(0)}
                </p>
              </div>
              <button
                onClick={handleAddToCart}
                className="btn-primary text-lg px-8 group"
              >
                <ShoppingCart className="h-5 w-5" />
                Add to Cart
                <ArrowRight className="h-5 w-5 group-hover:translate-x-1 transition-transform" />
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Configuration Drawer */}
      <JobItemDrawer
        item={selectedItem}
        isOpen={isDrawerOpen}
        onClose={() => setIsDrawerOpen(false)}
        onSave={handleSaveConfig}
      />
    </MainLayout>
  );
}
