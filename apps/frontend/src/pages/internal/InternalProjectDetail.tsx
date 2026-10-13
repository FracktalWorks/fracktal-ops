import { useState } from 'react';
import { useParams, Link, useNavigate } from 'react-router-dom';
import {
  FolderKanban, ArrowLeft, Mail, Package,
  HelpCircle, Eye, FileCheck, PackageCheck,
  Loader2, AlertCircle,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { getAuthHeaders } from '@/lib/api';
import { StatusBadge } from '@/components/shared/StatusBadge';
import { ModelThumbnail } from '@/components/parts/ModelThumbnail';
import { ModelViewer } from '@/components/quote/ModelViewer';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { getCleanModelUrl } from '@/lib/blobRegistry';
import { useProjectDetailQuery, useInvalidateInternalData } from '@/hooks/useInternalData';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

interface ProjectItem {
  id: string;
  fileName: string;
  fileUrl?: string;
  materialName?: string;
  processName?: string;
  color?: string;
  infillPercent?: number;
  quantity: number;
  unitPrice?: number;
  totalPrice?: number;
  dfmScore?: number;
  dfmVerdict?: string;
  dfmCheckedAt?: string;
  dfmReasons?: string[];
  helpRequested?: boolean;
  helpRequestedAt?: string;
  reviewStatus?: string;
  staffDecision?: string;
  staffDecisionReason?: string;
}

interface Project {
  id: string;
  name: string;
  /** Content-based name from the backend (lib/projectName.ts rule) */
  displayName?: string;
  customerEmail?: string;
  status: string;
  totalPrice?: number;
  notes?: string;
  createdAt: string;
  updatedAt: string;
  items: ProjectItem[];
}

const verdictColor: Record<string, string> = {
  pass: 'text-success',
  warn: 'text-warning',
  surcharge: 'text-warning',
  consult: 'text-amber-500',
  block: 'text-destructive',
  fail: 'text-destructive',
};

export default function InternalProjectDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();

  const { data, isLoading: loading, error: queryError } = useProjectDetailQuery(id);
  const project = (data || null) as Project | null;
  const error = queryError ? (queryError as Error).message || 'Failed to load project' : null;
  const [updating, setUpdating] = useState(false);
  const [viewingModel, setViewingModel] = useState<{ url: string; name: string } | null>(null);
  const { invalidateProject, invalidateProjects } = useInvalidateInternalData();

  const handleStatusUpdate = async (newStatus: string) => {
    if (!id) return;
    try {
      setUpdating(true);
      const res = await fetch(`${BACKEND}/api/projects/${id}`, {
        method: 'PATCH',
        headers: getAuthHeaders(),
        body: JSON.stringify({ status: newStatus }),
      });
      if (!res.ok) {
        const data = await res.json();
        throw new Error(data.detail || `HTTP ${res.status}`);
      }
      invalidateProject(id);
      invalidateProjects();
    } catch (err: any) {
      alert(`Failed to update status: ${err.message}`);
    } finally {
      setUpdating(false);
    }
  };

  const handleBuildQuote = () => {
    if (!project) return;
    navigate(`/dashboard/quote/new?projectId=${project.id}`);
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64 gap-3 text-muted-foreground">
        <Loader2 className="h-6 w-6 animate-spin" />
        Loading project…
      </div>
    );
  }

  if (error || !project) {
    return (
      <div className="max-w-2xl mx-auto text-center py-16">
        <div className="mx-auto h-20 w-20 rounded-2xl bg-muted flex items-center justify-center mb-6">
          <AlertCircle className="h-10 w-10 text-muted-foreground" />
        </div>
        <h1 className="text-2xl font-bold text-foreground">Project Not Found</h1>
        <p className="text-muted-foreground mt-2">{error || "This project doesn't exist"}</p>
        <button onClick={() => navigate('/dashboard/projects')} className="btn-primary mt-6">
          Back to Projects
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between animate-fade-in">
        <div>
          <Link
            to="/dashboard/projects"
            className="text-sm text-muted-foreground hover:text-foreground flex items-center gap-1 mb-2"
          >
            <ArrowLeft className="h-3 w-3" />
            Back to Projects
          </Link>
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <FolderKanban className="h-5 w-5 text-primary" />
            </div>
            <div>
              <div className="flex items-center gap-3">
                <h1 className="text-2xl font-bold text-foreground">{project.displayName || project.name}</h1>
                <StatusBadge domain="project" status={project.status} />
              </div>
              <p className="text-sm text-muted-foreground">
                Updated {new Date(project.updatedAt).toLocaleString()}
              </p>
            </div>
          </div>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Main */}
        <div className="lg:col-span-2 space-y-6">

          {/* Customer */}
          <div className="card-industrial p-5">
            <h2 className="font-semibold text-foreground mb-4 flex items-center gap-2">
              <Mail className="h-4 w-4 text-primary" />
              Customer
            </h2>
            <p className="text-sm text-foreground">{project.customerEmail || 'No email captured (guest session)'}</p>
            {project.notes && (
              <p className="text-sm text-muted-foreground mt-3 whitespace-pre-wrap">{project.notes}</p>
            )}
          </div>

          {/* Items */}
          <div className="card-industrial overflow-hidden">
            <div className="p-4 border-b border-border">
              <h2 className="font-semibold text-foreground flex items-center gap-2">
                <Package className="h-4 w-4 text-primary" />
                Items ({project.items.length})
              </h2>
            </div>
            <div className="divide-y divide-border">
              {project.items.length === 0 ? (
                <div className="p-8 text-center text-muted-foreground text-sm">
                  No items found in this project.
                </div>
              ) : (
                project.items.map((item) => {
                  const modelUrl = item.fileUrl ? (getCleanModelUrl(item.fileUrl) || item.fileUrl) : undefined;
                  return (
                    <div key={item.id} className="flex items-center gap-4 p-4">
                      <div
                        onClick={() => modelUrl && setViewingModel({ url: modelUrl, name: item.fileName })}
                        title={modelUrl ? 'Click to view 3D model' : undefined}
                        className={cn(
                          'h-12 w-12 rounded-xl bg-card border border-border overflow-hidden shrink-0 flex items-center justify-center relative group',
                          modelUrl && 'cursor-pointer hover:ring-2 hover:ring-primary/50 transition-all'
                        )}
                      >
                        {modelUrl ? (
                          <>
                            <ModelThumbnail modelUrl={modelUrl} className="h-full w-full object-cover" />
                            <div className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 flex items-center justify-center transition-opacity rounded-xl">
                              <Eye className="h-4 w-4 text-white drop-shadow-md" />
                            </div>
                          </>
                        ) : (
                          <Package className="h-5 w-5 text-muted-foreground" />
                        )}
                      </div>
                      <div className="flex-1 min-w-0">
                        {modelUrl ? (
                          <button
                            type="button"
                            onClick={() => setViewingModel({ url: modelUrl, name: item.fileName })}
                            className="font-mono text-sm font-medium text-foreground hover:text-primary transition-colors truncate inline-block max-w-full text-left"
                          >
                            {item.fileName}
                          </button>
                        ) : (
                          <p className="font-mono text-sm font-medium text-foreground truncate">
                            {item.fileName}
                          </p>
                        )}
                        <p className="text-xs text-muted-foreground">
                          {[item.processName, item.materialName, item.color, item.infillPercent != null ? `${item.infillPercent}% infill` : null]
                            .filter(Boolean).join(' • ')}
                        </p>
                        {item.dfmVerdict && (
                          <div className="mt-1">
                            <span className={cn('text-xs font-semibold px-2 py-0.5 rounded-full inline-block', {
                              'bg-emerald-500/10 text-emerald-500 border border-emerald-500/20': item.dfmVerdict === 'pass',
                              'bg-amber-500/10 text-amber-500 border border-amber-500/20': item.dfmVerdict === 'warn' || item.dfmVerdict === 'surcharge' || item.dfmVerdict === 'consult',
                              'bg-destructive/10 text-destructive border border-destructive/20': item.dfmVerdict === 'block' || item.dfmVerdict === 'fail',
                            })}>
                              DFM {item.dfmVerdict.toUpperCase()}{item.dfmScore != null ? ` (${item.dfmScore}/100)` : ''}
                            </span>
                            {item.dfmReasons && item.dfmReasons.length > 0 && (
                              <ul className="text-[11px] text-muted-foreground list-disc list-inside mt-1 space-y-0.5">
                                {item.dfmReasons.map((r, idx) => (
                                  <li key={idx}>{r}</li>
                                ))}
                              </ul>
                            )}
                          </div>
                        )}
                        {item.helpRequested && (
                          <div className="mt-1.5 flex items-center gap-1.5 text-xs text-amber-500 font-medium bg-amber-500/10 border border-amber-500/20 px-2.5 py-1 rounded-md w-fit">
                            <HelpCircle className="h-3.5 w-3.5 shrink-0" />
                            <span>Customer requested engineering review</span>
                          </div>
                        )}
                      </div>
                      <div className="text-right shrink-0">
                        <p className="font-mono font-semibold text-foreground">
                          ₹{(item.totalPrice || 0).toLocaleString()}
                        </p>
                        <p className="text-xs text-muted-foreground">Qty: {item.quantity}</p>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
            {project.items.length > 0 && (project.status === 'needs_help' || project.status === 'configuring' || project.status === 'in_review') && (
              <div className="p-4 bg-muted/30 border-t border-border flex justify-end gap-3">
                {(project.status === 'needs_help' || project.status === 'configuring') && (
                  <button
                    onClick={() => handleStatusUpdate('in_review')}
                    disabled={updating}
                    className="btn-secondary"
                  >
                    {updating ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Start Review'}
                  </button>
                )}
                <button onClick={handleBuildQuote} className="btn-primary">
                  Build Quote
                </button>
              </div>
            )}
          </div>
        </div>

        {/* Sidebar */}
        <div className="space-y-4">
          <div className="card-industrial p-5 space-y-4">
            <h2 className="font-semibold text-foreground">Project Summary</h2>
            <div className="flex justify-between text-sm">
              <span className="font-semibold text-foreground">Total</span>
              <span className="font-mono font-bold text-xl text-foreground">
                {/* project.totalPrice (project-level) is essentially never
                    populated -- sum the real per-item totals instead. See
                    the matching fix in InternalProjectsList.tsx. */}
                ₹{project.items.reduce((sum, i) => sum + (i.totalPrice || 0), 0).toLocaleString()}
              </span>
            </div>
          </div>
        </div>
      </div>

      {viewingModel && (
        <Dialog open={!!viewingModel} onOpenChange={(open) => !open && setViewingModel(null)}>
          <DialogContent className="max-w-4xl bg-card border-border text-foreground p-0 overflow-hidden rounded-2xl shadow-elevated">
            <div className="flex flex-col h-[650px]">
              <div className="flex items-center justify-between p-4 border-b border-border bg-muted/40 pr-12">
                <div className="flex items-center gap-2 min-w-0">
                  <Package className="h-5 w-5 text-primary shrink-0" />
                  <h3 className="font-semibold text-foreground text-sm font-mono truncate">{viewingModel.name}</h3>
                </div>
              </div>
              <div className="flex-1 relative bg-secondary/10">
                <ModelViewer
                  className="w-full h-full"
                  fileUrl={viewingModel.url}
                  onClose={() => setViewingModel(null)}
                />
              </div>
            </div>
          </DialogContent>
        </Dialog>
      )}
    </div>
  );
}
