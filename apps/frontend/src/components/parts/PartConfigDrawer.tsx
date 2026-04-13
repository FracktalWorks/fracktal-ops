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
    <div className="border-b border-[#2a2a2a]">
      <div
        role="button"
        tabIndex={0}
        onClick={() => setIsOpen(!isOpen)}
        onKeyDown={(e) => e.key === 'Enter' && setIsOpen(!isOpen)}
        className="w-full py-4 flex items-center justify-between hover:bg-[#1e1e1e] transition-colors cursor-pointer"
      >
        <span className={cn(
          'font-medium text-white',
          underlined && 'underline decoration-emerald-500 underline-offset-4'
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
          'fixed top-0 right-0 h-full w-full max-w-2xl bg-[#111] z-50 shadow-2xl',
          'transform transition-transform duration-300 ease-out',
          'overflow-y-auto',
          isOpen ? 'translate-x-0' : 'translate-x-full'
        )}
      >
        {/* Header */}
        <div className="sticky top-0 bg-[#111] z-10 px-6 py-4 border-b border-[#2a2a2a]">
          <div className="flex items-start justify-between">
            <div>
              <h2 className="text-xl font-semibold text-white">
                {part.name} <span className="text-gray-400">(Rev {part.revision})</span>
              </h2>
              <p className="text-sm text-gray-500 mt-1">
                Specify a configuration for {part.name}
              </p>
            </div>
            <button
              onClick={onClose}
              className="p-2 rounded-lg hover:bg-[#222] transition-colors text-gray-400 hover:text-white"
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
              className="border border-[#2a2a2a] rounded-xl"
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
                <MessageCircle className="h-4 w-4 text-gray-500 mt-1 shrink-0" />
                <textarea
                  value={part.comments || ''}
                  onChange={(e) => onConfigChange({ comments: e.target.value })}
                  placeholder="Add a comment about this part..."
                  className="flex-1 p-3 bg-[#1a1a1a] rounded-lg text-sm text-white placeholder-gray-500 border-0 outline-none resize-none focus:ring-1 focus:ring-white/20"
                  rows={3}
                />
              </div>
            </CollapsibleSection>

            {/* Technology and Material */}
            <CollapsibleSection 
              title="Technology and Material" 
              defaultOpen={true}
              rightContent={
                <button className="px-4 py-1.5 bg-[#2a2a2a] rounded-lg text-sm text-white hover:bg-[#333] transition-colors">
                  Configure
                </button>
              }
            >
              <div className="grid grid-cols-2 gap-6">
                <div>
                  <label className="text-sm text-gray-500 block mb-2">Technology</label>
                  <p className="text-white">{part.technology}</p>
                </div>
                <div>
                  <label className="text-sm text-gray-500 block mb-2">Material</label>
                  <p className="text-white">{part.material}</p>
                </div>
              </div>
            </CollapsibleSection>

            {/* Infill */}
            <CollapsibleSection title="Infill" underlined>
              <div className="space-y-3">
                <p className="text-sm text-gray-400">
                  Current: <span className="text-white">{part.infillPercent}%</span>
                </p>
                <div className="flex flex-wrap gap-2">
                  {infillOptions.map((option) => (
                    <button
                      key={option.id}
                      onClick={() => onConfigChange({ infillPercent: option.percent })}
                      className={cn(
                        'px-4 py-2 rounded-lg text-sm transition-colors',
                        part.infillPercent === option.percent
                          ? 'bg-emerald-600 text-white'
                          : 'bg-[#2a2a2a] text-gray-300 hover:bg-[#333]'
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
                        'px-4 py-2 rounded-lg text-sm transition-colors',
                        part.precisionId === option.id
                          ? 'bg-emerald-600 text-white'
                          : 'bg-[#2a2a2a] text-gray-300 hover:bg-[#333]'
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
              <p className="text-sm text-gray-500">
                Current orientation: <span className="text-white">{orientation}</span>
              </p>
            </CollapsibleSection>

            {/* Notes - Placeholder */}
            <CollapsibleSection title="Notes">
              <textarea
                placeholder="Add notes for this part..."
                className="w-full p-3 bg-[#1a1a1a] rounded-lg text-sm text-white placeholder-gray-500 border-0 outline-none resize-none focus:ring-1 focus:ring-white/20"
                rows={3}
              />
            </CollapsibleSection>
          </div>
        </div>
      </div>
    </>
  );
}
