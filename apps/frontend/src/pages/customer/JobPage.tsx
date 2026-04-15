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
    <div className="min-h-screen bg-[#0a0a0a]">
      {/* Header */}
      <div className="bg-[#111] border-b border-[#222]">
        <div className="max-w-6xl mx-auto px-6 py-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-4">
              <h1 className="text-xl font-semibold text-white">
                Parts <span className="text-gray-500">({currentJob.items.length})</span>
              </h1>
            </div>
            <div className="flex items-center gap-3">
              <Link
                to="/upload"
                className="flex items-center gap-2 px-4 py-2 bg-white text-black rounded-lg font-medium hover:bg-gray-100 transition-colors"
              >
                <Upload className="h-4 w-4" />
                Upload Part
              </Link>
              <button className="flex items-center gap-2 px-4 py-2 bg-[#222] text-white rounded-lg hover:bg-[#333] transition-colors">
                <Lock className="h-4 w-4" />
                Library
              </button>
              <button className="p-2 text-gray-400 hover:text-white transition-colors">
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
            className="flex items-center gap-2 px-6 py-3 bg-emerald-600 text-white rounded-lg font-medium hover:bg-emerald-700 transition-colors group"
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
