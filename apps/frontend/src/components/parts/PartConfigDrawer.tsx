import { useState } from 'react';
import { X, ChevronDown, ChevronUp, MessageCircle } from 'lucide-react';
import { cn } from '@/lib/utils';
import { ThreeModelViewer } from './ThreeModelViewer';
import { UnitsSelect, formatDimensions, type UnitType } from './UnitsSelect';

export interface PartConfigData {
  id: string;
  name: string;
  revision: number;
  modelUrl?: string;
  technology: string;
  material: string;
  infillPercent: number;
  precisionId: string;
  boundingBox: [number, number, number];
  comments?: string;
}

interface PartConfigDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  part: PartConfigData | null;
  units: UnitType;
  onUnitsChange: (units: UnitType) => void;
  onConfigChange: (config: Partial<PartConfigData>) => void;
  materials: { id: string; name: string }[];
  technologies: { id: string; name: string }[];
  infillOptions: { id: string; name: string; percent: number }[];
  precisionOptions: { id: string; name: string; layerHeight: number }[];
}

interface CollapsibleSectionProps {
  title: string;
  defaultOpen?: boolean;
  children: React.ReactNode;
  rightContent?: React.ReactNode;
  underlined?: boolean;
}

function CollapsibleSection({ 
  title, 
  defaultOpen = false, 
  children, 
  rightContent,
  underlined = false 
}: CollapsibleSectionProps) {
  const [isOpen, setIsOpen] = useState(defaultOpen);

  return (
    <div className="border-b border-border">
      <div
        role="button"
        tabIndex={0}
        onClick={() => setIsOpen(!isOpen)}
        onKeyDown={(e) => e.key === 'Enter' && setIsOpen(!isOpen)}
        className="w-full py-4 flex items-center justify-between hover:bg-secondary/40 transition-colors cursor-pointer"
      >
        <span className={cn(
          'font-medium text-foreground',
          underlined && 'underline decoration-primary underline-offset-4'
        )}>
          {title}
        </span>
        <div className="flex items-center gap-3" onClick={(e) => e.stopPropagation()}>
          {rightContent}
          <span className="cursor-pointer" onClick={() => setIsOpen(!isOpen)}>
            {isOpen ? (
              <ChevronUp className="h-4 w-4 text-gray-500" />
            ) : (
              <ChevronDown className="h-4 w-4 text-gray-500" />
            )}
          </span>
        </div>
      </div>
      {isOpen && (
        <div className="pb-4">
          {children}
        </div>
      )}
    </div>
  );
}

export function PartConfigDrawer({
  isOpen,
  onClose,
  part,
  units,
  onUnitsChange,
  onConfigChange,
  materials,
  technologies,
  infillOptions,
  precisionOptions,
}: PartConfigDrawerProps) {
  const [orientation, setOrientation] = useState('FRONT');

  if (!part) return null;

  return (
    <>
      {/* Backdrop */}
      <div
        className={cn(
          'fixed inset-0 bg-black/60 z-40 transition-opacity duration-300',
          isOpen ? 'opacity-100' : 'opacity-0 pointer-events-none'
        )}
        onClick={onClose}
      />

      {/* Drawer */}
      <div
        className={cn(
          'fixed top-0 right-0 h-full w-full max-w-2xl bg-card border-l border-border z-50 shadow-elevated',
          'transform transition-transform duration-300 ease-out',
          'overflow-y-auto',
          isOpen ? 'translate-x-0' : 'translate-x-full'
        )}
      >
        {/* Header */}
        <div className="sticky top-0 bg-card/95 backdrop-blur-md z-10 px-6 py-4 border-b border-border shadow-sm">
          <div className="flex items-start justify-between">
            <div>
              <h2 className="text-xl font-semibold text-foreground">
                {part.name} <span className="text-muted-foreground">(Rev {part.revision})</span>
              </h2>
              <p className="text-sm text-muted-foreground mt-1">
                Specify a configuration for {part.name}
              </p>
            </div>
            <button
              onClick={onClose}
              className="p-2 rounded-lg hover:bg-secondary transition-colors text-muted-foreground hover:text-foreground"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {/* Content */}
        <div className="px-6 py-4">
          {/* 3D Viewer */}
          <div className="mb-6">
            <ThreeModelViewer
              modelUrl={part.modelUrl}
              className="border border-border rounded-xl shadow-inner"
              onOrientationChange={setOrientation}
            />
          </div>

          {/* Units Dropdown - Below 3D Viewer */}
          <div className="mb-6 flex items-center gap-3">
            <span className="text-sm text-gray-400">Display Units:</span>
            <UnitsSelect value={units} onChange={onUnitsChange} />
            <span className="text-sm text-gray-500 ml-auto">
              {formatDimensions(part.boundingBox, units)}
            </span>
          </div>

          {/* Collapsible Sections */}
          <div className="space-y-0">
            {/* Comments */}
            <CollapsibleSection title="Comments" defaultOpen={false}>
              <div className="flex items-start gap-3">
                <MessageCircle className="h-4 w-4 text-muted-foreground mt-1 shrink-0" />
                <textarea
                  value={part.comments || ''}
                  onChange={(e) => onConfigChange({ comments: e.target.value })}
                  placeholder="Add a comment about this part..."
                  className="flex-1 p-3 bg-secondary/60 rounded-lg text-sm text-foreground placeholder:text-muted-foreground border border-border outline-none resize-none focus:ring-2 focus:ring-primary/20"
                  rows={3}
                />
              </div>
            </CollapsibleSection>

            {/* Technology and Material */}
            <CollapsibleSection 
              title="Technology and Material" 
              defaultOpen={true}
              rightContent={
                <button className="px-4 py-1.5 bg-secondary rounded-lg text-sm text-foreground hover:bg-secondary/80 transition-colors border border-border/50 shadow-sm">
                  Configure
                </button>
              }
            >
              <div className="grid grid-cols-2 gap-6">
                <div>
                  <label className="text-sm text-muted-foreground block mb-2">Technology</label>
                  <p className="text-foreground font-medium">{part.technology}</p>
                </div>
                <div>
                  <label className="text-sm text-muted-foreground block mb-2">Material</label>
                  <p className="text-foreground font-medium">{part.material}</p>
                </div>
              </div>
            </CollapsibleSection>

            {/* Infill */}
            <CollapsibleSection title="Infill" underlined>
              <div className="space-y-3">
                <p className="text-sm text-muted-foreground">
                  Current: <span className="text-foreground font-semibold">{part.infillPercent}%</span>
                </p>
                <div className="flex flex-wrap gap-2">
                  {infillOptions.map((option) => (
                    <button
                      key={option.id}
                      onClick={() => onConfigChange({ infillPercent: option.percent })}
                      className={cn(
                        'px-4 py-2 rounded-lg text-sm transition-all shadow-sm font-medium border',
                        part.infillPercent === option.percent
                          ? 'bg-primary text-primary-foreground border-primary shadow-glow scale-105'
                          : 'bg-secondary/60 text-muted-foreground border-border/60 hover:bg-secondary hover:text-foreground'
                      )}
                    >
                      {option.name} ({option.percent}%)
                    </button>
                  ))}
                </div>
              </div>
            </CollapsibleSection>

            {/* Precision */}
            <CollapsibleSection title="Precision">
              <div className="space-y-3">
                <div className="flex flex-wrap gap-2">
                  {precisionOptions.map((option) => (
                    <button
                      key={option.id}
                      onClick={() => onConfigChange({ precisionId: option.id })}
                      className={cn(
                        'px-4 py-2 rounded-lg text-sm transition-all shadow-sm font-medium border',
                        part.precisionId === option.id
                          ? 'bg-primary text-primary-foreground border-primary shadow-glow scale-105'
                          : 'bg-secondary/60 text-muted-foreground border-border/60 hover:bg-secondary hover:text-foreground'
                      )}
                    >
                      {option.name} ({option.layerHeight}mm)
                    </button>
                  ))}
                </div>
              </div>
            </CollapsibleSection>

            {/* Supports - Placeholder */}
            <CollapsibleSection title="Supports">
              <p className="text-sm text-gray-500">Support configuration coming soon...</p>
            </CollapsibleSection>

            {/* Color - Placeholder */}
            <CollapsibleSection title="Color">
              <p className="text-sm text-gray-500">Color selection coming soon...</p>
            </CollapsibleSection>

            {/* Orientation - Placeholder */}
            <CollapsibleSection title="Orientation">
              <p className="text-sm text-muted-foreground">
                Current orientation: <span className="text-foreground font-semibold">{orientation}</span>
              </p>
            </CollapsibleSection>

            {/* Notes - Placeholder */}
            <CollapsibleSection title="Notes">
              <textarea
                placeholder="Add notes for this part..."
                className="w-full p-3 bg-secondary/60 rounded-lg text-sm text-foreground placeholder:text-muted-foreground border border-border outline-none resize-none focus:ring-2 focus:ring-primary/20"
                rows={3}
              />
            </CollapsibleSection>
          </div>
        </div>
      </div>
    </>
  );
}
