import { useState, useEffect } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useAdminStore } from '@/store/adminStore';
import { PartCard, type PartCardItem } from '@/components/parts/PartCard';
import { PartConfigDrawer, type PartConfigData } from '@/components/parts/PartConfigDrawer';
import type { UnitType } from '@/components/parts/UnitsSelect';
import {
  Upload,
  Lock,
  HelpCircle,
  ShoppingCart,
  ArrowRight,
} from 'lucide-react';

export default function JobPage() {
  const navigate = useNavigate();
  const {
    currentJob,
    addToCart,
    calculateItemPricing,
    updateItemConfig,
    updateItemViewer,
    updateItemComments,
  } = useCustomerJobStore();
  
  const { materials, infillOptions, precisionOptions, processes } = useAdminStore();

  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [isDrawerOpen, setIsDrawerOpen] = useState(false);
  const [expandedComments, setExpandedComments] = useState<Set<string>>(new Set());

  // Redirect if no job
  useEffect(() => {
    if (!currentJob || currentJob.items.length === 0) {
      navigate('/upload');
    }
  }, [currentJob, navigate]);

  // Auto-calculate pricing for items without pricing
  useEffect(() => {
    if (!currentJob) return;

    const itemsWithoutPricing = currentJob.items.filter((item) => !item.pricing);
    if (itemsWithoutPricing.length > 0) {
      itemsWithoutPricing.forEach((item) => {
        setTimeout(() => calculateItemPricing(item.id), Math.random() * 500);
      });
    }
  }, [currentJob?.items.length]);

  const handleOpenDrawer = (itemId: string) => {
    setSelectedItemId(itemId);
    setIsDrawerOpen(true);
  };

  const handleCloseDrawer = () => {
    setIsDrawerOpen(false);
    setSelectedItemId(null);
  };

  const handleUnitsChange = (itemId: string, units: UnitType) => {
    updateItemViewer(itemId, { units });
  };

  const handleQuantityChange = (itemId: string, quantity: number) => {
    updateItemConfig(itemId, { quantity });
    calculateItemPricing(itemId);
  };

  const handleConfigChange = (itemId: string, config: Partial<PartConfigData>) => {
    if (config.infillPercent !== undefined) {
      updateItemConfig(itemId, { infillPercent: config.infillPercent });
    }
    if (config.precisionId !== undefined) {
      updateItemConfig(itemId, { precisionId: config.precisionId });
    }
    if (config.comments !== undefined) {
      updateItemComments(itemId, config.comments);
    }
    calculateItemPricing(itemId);
  };

  const toggleComments = (itemId: string) => {
    const newExpanded = new Set(expandedComments);
    if (newExpanded.has(itemId)) {
      newExpanded.delete(itemId);
    } else {
      newExpanded.add(itemId);
    }
    setExpandedComments(newExpanded);
  };

  const handleAddAllToCart = () => {
    if (!currentJob) return;
    const itemIds = currentJob.items.filter((item) => item.pricing).map((item) => item.id);
    addToCart(itemIds);
    navigate('/checkout');
  };

  if (!currentJob) return null;

  // Get selected item for drawer
  const selectedItem = selectedItemId
    ? currentJob.items.find((item) => item.id === selectedItemId)
    : null;

  // Convert JobItem to PartCardItem
  const convertToPartCardItem = (item: typeof currentJob.items[0]): PartCardItem => ({
    id: item.id,
    name: item.file.name.replace(/\.[^/.]+$/, ''), // Remove extension
    revision: item.revision,
    thumbnailUrl: item.file.url,
    status: item.file.analysisStatus === 'ready' ? 'ready' : item.file.analysisStatus === 'error' ? 'error' : 'processing',
    existsInLibrary: item.existsInLibrary,
    technology: `FDM (Price Equation(In Test))`,
    material: materials.find((m) => m.id === item.config.materialId)?.name || 'PLA',
    boundingBox: item.file.boundingBox,
    quantity: item.config.quantity,
    unitPrice: item.pricing?.unitPrice || 0,
    totalPrice: item.pricing?.totalPrice || 0,
  });

  // Convert JobItem to PartConfigData
  const convertToPartConfigData = (item: typeof currentJob.items[0]): PartConfigData => ({
    id: item.id,
    name: item.file.name.replace(/\.[^/.]+$/, ''),
    revision: item.revision,
    modelUrl: item.file.url,
    technology: 'FDM (Price Equation(In Test))',
    material: materials.find((m) => m.id === item.config.materialId)?.name || 'PLA',
    infillPercent: item.config.infillPercent,
    precisionId: item.config.precisionId,
    boundingBox: item.file.boundingBox,
    comments: item.comments,
  });

  return (
    <div className="min-h-screen bg-transparent pb-16">
      {/* Floating Glassmorphic Header Card */}
      <div className="sticky top-4 z-30 max-w-6xl mx-auto px-6 pt-4 transition-all duration-300">
        <div className="group relative rounded-2xl bg-gradient-to-r from-card/95 via-card/90 to-card/95 backdrop-blur-xl border border-border/70 p-6 shadow-[0_10px_35px_rgba(0,0,0,0.25)] transition-all duration-500 hover:border-primary/60 hover:shadow-[0_0_35px_hsl(var(--primary)/0.25)] hover:-translate-y-0.5 overflow-hidden">
          {/* Ambient light effects inside card */}
          <div className="pointer-events-none absolute -right-20 -top-20 h-52 w-52 rounded-full bg-primary/15 blur-[70px] transition-all duration-500 group-hover:bg-primary/25 group-hover:scale-125 opacity-70" />
          <div className="pointer-events-none absolute -left-20 -bottom-20 h-52 w-52 rounded-full bg-accent/15 blur-[70px] transition-all duration-500 group-hover:bg-accent/25 group-hover:scale-125 opacity-50" />
          
          <div className="relative z-10 flex items-center justify-between">
            <div className="flex items-center gap-4">
              <h1 className="text-2xl font-extrabold text-foreground tracking-tight bg-gradient-to-r from-foreground via-foreground to-primary/80 bg-clip-text">
                Parts <span className="text-muted-foreground font-normal text-lg">({currentJob.items.length})</span>
              </h1>
            </div>
            <div className="flex items-center gap-3">
              <Link
                to="/upload"
                className="btn-3d flex items-center gap-2 px-4 py-2 rounded-xl font-medium transition-all shadow-glow"
              >
                <Upload className="h-4 w-4" />
                Upload Part
              </Link>
              <button className="flex items-center gap-2 px-4 py-2 bg-secondary text-foreground rounded-xl hover:bg-secondary/80 transition-all border border-border/50 shadow-sm font-medium">
                <Lock className="h-4 w-4" />
                Library
              </button>
              <button className="p-2 text-muted-foreground hover:text-foreground transition-colors">
                <HelpCircle className="h-5 w-5" />
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Parts List */}
      <div className="max-w-6xl mx-auto px-6 py-6">
        <div className="space-y-4">
          {currentJob.items.map((item) => (
            <PartCard
              key={item.id}
              item={convertToPartCardItem(item)}
              units={item.viewer.units}
              onUnitsChange={(units) => handleUnitsChange(item.id, units)}
              onQuantityChange={(qty) => handleQuantityChange(item.id, qty)}
              onOpenDrawer={() => handleOpenDrawer(item.id)}
              onCommentsToggle={() => toggleComments(item.id)}
              commentsExpanded={expandedComments.has(item.id)}
            />
          ))}
        </div>

        {/* Bottom Actions */}
        <div className="mt-8 flex justify-end">
          <button
            onClick={handleAddAllToCart}
            className="btn-3d flex items-center gap-2 px-6 py-3 rounded-xl font-medium transition-all group shadow-glow"
          >
            <ShoppingCart className="h-5 w-5" />
            Add All to Cart
            <ArrowRight className="h-4 w-4 opacity-0 -ml-2 group-hover:opacity-100 group-hover:ml-0 transition-all" />
          </button>
        </div>
      </div>

      {/* Configuration Drawer */}
      <PartConfigDrawer
        isOpen={isDrawerOpen}
        onClose={handleCloseDrawer}
        part={selectedItem ? convertToPartConfigData(selectedItem) : null}
        units={selectedItem?.viewer.units || 'mm'}
        onUnitsChange={(units) => selectedItemId && handleUnitsChange(selectedItemId, units)}
        onConfigChange={(config) => selectedItemId && handleConfigChange(selectedItemId, config)}
        materials={materials.map((m) => ({ id: m.id, name: m.name }))}
        technologies={processes.map((p) => ({ id: p.id, name: p.name }))}
        infillOptions={infillOptions.map((o) => ({ id: o.id, name: o.name, percent: o.percent }))}
        precisionOptions={precisionOptions.map((o) => ({ id: o.id, name: o.name, layerHeight: o.layerHeight }))}
      />
    </div>
  );
}
