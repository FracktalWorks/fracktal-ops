import { useEffect, useState } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { ChevronLeft, Package, Calendar, Tag, CreditCard, Box, X, Upload } from 'lucide-react';
import { useProjectStore, type SavedProject } from '@/store/projectStore';
import { cn } from '@/lib/utils';
import { ModelThumbnail } from '@/components/parts/ModelThumbnail';
import { ModelViewer } from '@/components/quote/ModelViewer';

export default function ProjectDetailPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { projects, setActiveSessionProject } = useProjectStore();
  const [project, setProject] = useState<SavedProject | null>(null);
  const [is3DActive, setIs3DActive] = useState(false);
  const [selectedModelUrl, setSelectedModelUrl] = useState<string | null>(null);

  useEffect(() => {
    if (id) {
      const p = projects.find(p => p.id === id || p.backendId === id);
      if (p) setProject(p);
    }
  }, [id, projects]);

  if (!project) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[50vh] text-center">
        <Package className="h-12 w-12 text-gray-700 mb-4" />
        <h2 className="text-xl font-medium text-white mb-2">Project not found</h2>
        <p className="text-gray-400 mb-6">The project you are looking for does not exist.</p>
        <button
          onClick={() => navigate('/projects')}
          className="px-4 py-2 bg-[#222] hover:bg-[#333] text-white rounded-lg transition-colors flex items-center gap-2"
        >
          <ChevronLeft className="h-4 w-4" />
          Back to Projects
        </button>
      </div>
    );
  }

  const statusColors = {
    needs_help: 'text-amber-400 bg-amber-400/10 border-amber-400/20',
    in_review: 'text-blue-400 bg-blue-400/10 border-blue-400/20',
    quoted: 'text-emerald-400 bg-emerald-400/10 border-emerald-400/20',
    ordered: 'text-purple-400 bg-purple-400/10 border-purple-400/20',
  };

  const statusLabels = {
    needs_help: 'Needs Help',
    in_review: 'In Review',
    quoted: 'Quoted',
    ordered: 'Ordered',
  };

  return (
    <div className="max-w-7xl mx-auto px-4 py-8">
      {/* Header */}
      <button
        onClick={() => navigate('/projects')}
        className="flex items-center gap-2 text-sm text-gray-400 hover:text-white transition-colors mb-6"
      >
        <ChevronLeft className="h-4 w-4" />
        Back to Projects
      </button>

      <div className="flex flex-col md:flex-row md:items-start justify-between gap-4 mb-8">
        <div>
          <div className="flex items-center gap-3 mb-2">
            <h1 className="text-2xl font-bold text-white">{project.name}</h1>
          </div>
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm text-gray-400">
            <div className="flex items-center gap-1.5">
              <Calendar className="h-4 w-4" />
              {new Date(project.savedAt).toLocaleDateString()}
            </div>
            <div className="flex items-center gap-1.5">
              <Package className="h-4 w-4" />
              {project.items?.length || 0} Parts
            </div>
          </div>
        </div>
        <button
          onClick={() => {
            setActiveSessionProject(project.id);
            navigate('/');
          }}
          className="flex items-center gap-2 px-4 py-2 bg-primary/20 hover:bg-primary/30 border border-primary/30 text-primary rounded-lg text-sm font-semibold transition-all shrink-0 self-start md:self-center"
        >
          <Upload className="h-4 w-4" />
          Add Files
        </button>
      </div>

      {/* Items List */}
      <div className="space-y-4">
        <h2 className="text-lg font-semibold text-white mb-4">Project Parts</h2>
        
        {project.items?.length === 0 ? (
          <div className="text-center py-12 bg-[#111] rounded-xl border border-[#222]">
            <Box className="h-10 w-10 text-gray-600 mx-auto mb-3" />
            <p className="text-gray-400">No parts in this project.</p>
          </div>
        ) : (
          <div className="grid gap-4">
            {project.items?.map((item, index) => (
              <div
                key={item.id || index}
                onClick={() => {
                  setActiveSessionProject(project.id);
                  navigate('/');
                }}
                className="bg-[#111] border border-[#222] rounded-xl p-5 flex flex-col md:flex-row md:items-center gap-6 hover:border-[#333] cursor-pointer transition-all duration-300 hover:shadow-[0_0_20px_rgba(0,0,0,0.3)]"
              >
                
                {/* Thumbnail placeholder or actual image */}
                {item.fileUrl ? (
                  <ModelThumbnail
                    modelUrl={item.fileUrl}
                    className="w-16 h-16"
                    onClick={(e) => {
                      e.stopPropagation();
                      setSelectedModelUrl(item.fileUrl || null);
                      setIs3DActive(true);
                    }}
                  />
                ) : (
                  <div className="w-16 h-16 rounded-lg bg-[#1a1a1a] border border-[#333] flex items-center justify-center shrink-0">
                    <Box className="h-8 w-8 text-gray-600" />
                  </div>
                )}
                
                {/* Info */}
                <div className="flex-1 min-w-0">
                  <h3 className="text-base font-semibold text-white mb-1 truncate">{item.fileName}</h3>
                  <div className="flex flex-wrap items-center gap-4 text-sm text-gray-400">
                    {item.materialName && (
                      <div className="flex items-center gap-1.5">
                        <Tag className="h-3.5 w-3.5" />
                        {item.materialName}
                      </div>
                    )}
                    {item.color && (
                      <div className="flex items-center gap-1.5">
                        <div className="w-3 h-3 rounded-full border border-[#444]" style={{ backgroundColor: item.color.toLowerCase() }} />
                        {item.color}
                      </div>
                    )}
                    <div>Qty: {item.quantity}</div>
                    {item.infillPercent !== undefined && (
                      <div>Infill: {item.infillPercent}%</div>
                    )}
                  </div>
                </div>

                {/* Pricing / Rate */}
                {(item.unitPrice || item.totalPrice) && (
                  <div className="flex md:flex-col items-end gap-1.5 shrink-0 text-right">
                    {item.totalPrice != null && (
                      <div className="text-base font-mono font-semibold text-cyan-300">
                        ₹{item.totalPrice.toLocaleString('en-IN', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}
                      </div>
                    )}
                    {item.unitPrice != null && item.quantity > 1 && (
                      <div className="text-[10px] text-gray-500">
                        ₹{item.unitPrice.toFixed(0)} each
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 3D Modal */}
      {is3DActive && selectedModelUrl && (
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          <div
            className="absolute inset-0 bg-black/60 backdrop-blur-md"
            onClick={() => setIs3DActive(false)}
          />
          <div className="relative w-[95vw] md:w-[85vw] max-w-4xl h-[60vh] md:h-[80vh] max-h-[750px] bg-[#0a0a0a] rounded-xl border border-[#222] shadow-2xl overflow-hidden">
            <button
              onClick={() => setIs3DActive(false)}
              className="absolute top-6 right-6 z-40 p-2 rounded bg-black/80 backdrop-blur hover:bg-neutral-800"
            >
              <X className="h-5 w-5 text-white" />
            </button>
            <ModelViewer className="w-full h-full" fileUrl={selectedModelUrl} />
          </div>
        </div>
      )}
    </div>
  );
}
