import { useState, useEffect } from 'react';
import { cn } from '@/lib/utils';
import type { JobItem, JobItemConfig } from '@/types/job';
import { mockMaterials, mockProcesses, mockInfills, mockPrecisions, mockPrinters } from '@/lib/mockData';
import { 
  X, 
  Box, 
  Check,
  Minus,
  Plus,
  Sparkles,
  ChevronRight
} from 'lucide-react';

interface JobItemDrawerProps {
  item: JobItem | null;
  isOpen: boolean;
  onClose: () => void;
  onSave: (itemId: string, config: Partial<JobItemConfig>) => void;
}

export function JobItemDrawer({ item, isOpen, onClose, onSave }: JobItemDrawerProps) {
  const [config, setConfig] = useState<JobItemConfig | null>(null);

  useEffect(() => {
    if (item) {
      setConfig({ ...item.config });
    }
  }, [item]);

  if (!item || !config) return null;

  const handleSave = () => {
    onSave(item.id, config);
    onClose();
  };

  const volumeCm3 = item.file.volumeMm3 ? (item.file.volumeMm3 / 1000).toFixed(1) : '—';
  const dims = item.file.boundingBox
    ? item.file.boundingBox.map(d => d.toFixed(0)).join(' × ')
    : '— × — × —';

  return (
    <>
      {/* Backdrop */}
      <div 
        className={cn(
          'fixed inset-0 bg-background/80 backdrop-blur-sm z-40 transition-opacity',
          isOpen ? 'opacity-100' : 'opacity-0 pointer-events-none'
        )}
        onClick={onClose}
      />

      {/* Drawer */}
      <div 
        className={cn(
          'fixed right-0 top-0 h-full w-full max-w-lg bg-card border-l border-border shadow-2xl z-50 transition-transform duration-300',
          isOpen ? 'translate-x-0' : 'translate-x-full'
        )}
      >
        {/* Header */}
        <div className="flex items-center justify-between p-4 border-b border-border">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-lg bg-muted flex items-center justify-center">
              <Box className="h-5 w-5 text-muted-foreground" />
            </div>
            <div>
              <h3 className="font-mono text-sm font-semibold text-foreground truncate max-w-[250px]">
                {item.file.name}
              </h3>
              <p className="text-xs text-muted-foreground">
                {volumeCm3} cm³ • {dims} mm
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted transition-colors"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Content */}
        <div className="flex-1 overflow-y-auto p-4 space-y-6">
          {/* Technology/Process */}
          <div className="space-y-3">
            <label className="text-sm font-medium text-foreground">Technology</label>
            <div className="grid grid-cols-3 gap-2">
              {mockProcesses.map((process) => (
                <button
                  key={process.id}
                  onClick={() => setConfig({ ...config, processId: process.id })}
                  className={cn(
                    'p-3 rounded-lg border text-center transition-all',
                    config.processId === process.id
                      ? 'border-primary bg-primary/10'
                      : 'border-border hover:border-primary/50'
                  )}
                >
                  <p className="font-medium text-sm text-foreground">{process.name}</p>
                  <p className="text-[10px] text-muted-foreground mt-0.5">{process.description}</p>
                </button>
              ))}
            </div>
          </div>

          {/* Material */}
          <div className="space-y-3">
            <label className="text-sm font-medium text-foreground">Material</label>
            <div className="grid gap-2">
              {mockMaterials.filter(m => m.available).map((material) => (
                <button
                  key={material.id}
                  onClick={() => setConfig({ ...config, materialId: material.id })}
                  className={cn(
                    'flex items-center gap-3 p-3 rounded-lg border transition-all',
                    config.materialId === material.id
                      ? 'border-primary bg-primary/10'
                      : 'border-border hover:border-primary/50'
                  )}
                >
                  <div 
                    className="h-4 w-4 rounded-full ring-2 ring-background"
                    style={{ backgroundColor: material.color }}
                  />
                  <div className="flex-1 text-left">
                    <p className="font-medium text-sm text-foreground">{material.name}</p>
                  </div>
                  <span className="text-xs font-mono text-muted-foreground">
                    ₹{material.costPerKg}/kg
                  </span>
                  {config.materialId === material.id && (
                    <Check className="h-4 w-4 text-primary" />
                  )}
                </button>
              ))}
            </div>
          </div>

          {/* Printer */}
          <div className="space-y-3">
            <label className="text-sm font-medium text-foreground">Printer</label>
            <div className="grid gap-2">
              {mockPrinters.filter(p => p.available).map((printer) => (
                <button
                  key={printer.id}
                  onClick={() => setConfig({ ...config, printerId: printer.id })}
                  className={cn(
                    'flex items-center gap-3 p-3 rounded-lg border transition-all',
                    config.printerId === printer.id
                      ? 'border-primary bg-primary/10'
                      : 'border-border hover:border-primary/50'
                  )}
                >
                  <div className="flex-1 text-left">
                    <p className="font-medium text-sm text-foreground">{printer.name}</p>
                    <p className="text-xs text-muted-foreground">
                      {printer.buildVolume.x} × {printer.buildVolume.y} × {printer.buildVolume.z} mm
                    </p>
                  </div>
                  <span className="text-xs font-mono text-muted-foreground">
                    ₹{printer.costPerHour}/hr
                  </span>
                  {config.printerId === printer.id && (
                    <Check className="h-4 w-4 text-primary" />
                  )}
                </button>
              ))}
            </div>
          </div>

          {/* Infill & Layer Height */}
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-3">
              <label className="text-sm font-medium text-foreground">Infill</label>
              <div className="space-y-2">
                {mockInfills.map((infill) => (
                  <button
                    key={infill.id}
                    onClick={() => setConfig({ ...config, infillId: infill.id })}
                    className={cn(
                      'w-full flex items-center justify-between p-2 rounded-lg border transition-all text-left',
                      config.infillId === infill.id
                        ? 'border-primary bg-primary/10'
                        : 'border-border hover:border-primary/50'
                    )}
                  >
                    <span className="text-sm text-foreground">{infill.name}</span>
                    <span className="text-xs font-mono text-muted-foreground">{infill.percentage}%</span>
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-3">
              <label className="text-sm font-medium text-foreground">Layer Height</label>
              <div className="space-y-2">
                {mockPrecisions.map((precision) => (
                  <button
                    key={precision.id}
                    onClick={() => setConfig({ ...config, precisionId: precision.id })}
                    className={cn(
                      'w-full flex items-center justify-between p-2 rounded-lg border transition-all text-left',
                      config.precisionId === precision.id
                        ? 'border-primary bg-primary/10'
                        : 'border-border hover:border-primary/50'
                    )}
                  >
                    <span className="text-sm text-foreground">{precision.name}</span>
                    <span className="text-xs font-mono text-muted-foreground">{precision.layerHeight}mm</span>
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Quantity */}
          <div className="space-y-3">
            <label className="text-sm font-medium text-foreground">Quantity</label>
            <div className="flex items-center gap-3">
              <button
                onClick={() => setConfig({ ...config, quantity: Math.max(1, config.quantity - 1) })}
                disabled={config.quantity <= 1}
                className="flex h-10 w-10 items-center justify-center rounded-lg border border-border bg-card text-foreground transition-colors hover:bg-muted disabled:opacity-50"
              >
                <Minus className="h-4 w-4" />
              </button>
              <input
                type="number"
                value={config.quantity}
                onChange={(e) => setConfig({ ...config, quantity: Math.max(1, parseInt(e.target.value) || 1) })}
                className="input-field w-24 text-center font-mono"
                min={1}
              />
              <button
                onClick={() => setConfig({ ...config, quantity: config.quantity + 1 })}
                className="flex h-10 w-10 items-center justify-center rounded-lg border border-border bg-card text-foreground transition-colors hover:bg-muted"
              >
                <Plus className="h-4 w-4" />
              </button>
            </div>
          </div>

          {/* Post-processing */}
          <div className="space-y-3">
            <label className="text-sm font-medium text-foreground">Post-Processing</label>
            <div className="space-y-2">
              {[
                { key: 'smoothing', label: 'Surface Smoothing', desc: 'Chemical or mechanical smoothing' },
                { key: 'painting', label: 'Painting', desc: 'Custom color finish' },
                { key: 'assembly', label: 'Assembly Required', desc: 'Multi-part assembly' },
              ].map((option) => (
                <label
                  key={option.key}
                  className="flex items-center gap-3 p-3 rounded-lg border border-border hover:border-primary/50 cursor-pointer transition-colors"
                >
                  <input
                    type="checkbox"
                    checked={config.postProcessing[option.key as keyof typeof config.postProcessing] as boolean}
                    onChange={(e) => setConfig({
                      ...config,
                      postProcessing: {
                        ...config.postProcessing,
                        [option.key]: e.target.checked,
                      },
                    })}
                    className="h-4 w-4 accent-primary"
                  />
                  <div className="flex-1">
                    <p className="text-sm font-medium text-foreground">{option.label}</p>
                    <p className="text-xs text-muted-foreground">{option.desc}</p>
                  </div>
                </label>
              ))}
            </div>
          </div>

          {/* Notes */}
          <div className="space-y-3">
            <label className="text-sm font-medium text-foreground">Notes</label>
            <textarea
              value={config.notes}
              onChange={(e) => setConfig({ ...config, notes: e.target.value })}
              placeholder="Add any special instructions..."
              className="input-field min-h-[80px] resize-none"
            />
          </div>
        </div>

        {/* Footer */}
        <div className="p-4 border-t border-border bg-card">
          <button
            onClick={handleSave}
            className="w-full btn-primary group"
          >
            <Sparkles className="h-4 w-4" />
            Save Configuration
            <ChevronRight className="h-4 w-4 opacity-0 -ml-2 group-hover:opacity-100 group-hover:ml-0 transition-all" />
          </button>
        </div>
      </div>
    </>
  );
}
