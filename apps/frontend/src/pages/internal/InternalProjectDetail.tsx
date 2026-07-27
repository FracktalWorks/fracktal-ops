import { useEffect, useState } from 'react';
import { useParams, Link, useNavigate } from 'react-router-dom';
import {
  FolderKanban, ArrowLeft, Mail, Package,
  HelpCircle, Eye, FileCheck, PackageCheck,
  Loader2, AlertCircle,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { getAuthHeaders } from '@/lib/api';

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
}

interface Project {
  id: string;
  name: string;
  customerEmail?: string;
  status: string;
  totalPrice?: number;
  notes?: string;
  createdAt: string;
  updatedAt: string;
  items: ProjectItem[];
}

const statusConfig: Record<string, { label: string; color: string; icon: any }> = {
  configuring: { label: 'Configuring', color: 'bg-muted text-muted-foreground', icon: FolderKanban },
  needs_help:  { label: 'Needs Help',  color: 'bg-amber-500/10 text-amber-500', icon: HelpCircle },
  in_review:   { label: 'In Review',   color: 'bg-blue-500/10 text-blue-500',   icon: Eye },
  quoted:      { label: 'Quoted',      color: 'bg-purple-500/10 text-purple-500', icon: FileCheck },
  ordered:     { label: 'Ordered',     color: 'bg-success/10 text-success',     icon: PackageCheck },
};

const verdictColor: Record<string, string> = {
  pass: 'text-success',
  warn: 'text-amber-500',
  fail: 'text-destructive',
};

export default function InternalProjectDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();

  const [project, setProject] = useState<Project | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState<string | null>(null);
  const [updating, setUpdating] = useState(false);

  const fetchProject = async () => {
    if (!id) return;
    try {
      setLoading(true);
      setError(null);
      const res = await fetch(`${BACKEND}/api/projects/${id}`, {
        headers: getAuthHeaders(),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setProject(data.project);
    } catch (err: any) {
      setError(err.message || 'Failed to load project');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { fetchProject(); }, [id]);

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
      await fetchProject();
    } catch (err: any) {
      alert(`Failed to update status: ${err.message}`);
    } finally {
      setUpdating(false);
    }
  };

  const handleBuildQuote = () => {
    if (!project) return;
    navigate(`/internal/quote/new?projectId=${project.id}`);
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
        <button onClick={() => navigate('/internal/projects')} className="btn-primary mt-6">
          Back to Projects
        </button>
      </div>
    );
  }

  const sc = statusConfig[project.status] || statusConfig.configuring;
  const StatusIcon = sc.icon;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between animate-fade-in">
        <div>
          <Link
            to="/internal/projects"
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
                <h1 className="text-2xl font-bold text-foreground">{project.name}</h1>
                <span className={cn('px-3 py-1 rounded-full text-xs font-medium flex items-center gap-1.5', sc.color)}>
                  <StatusIcon className="h-3 w-3" />
                  {sc.label}
                </span>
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
                project.items.map((item) => (
                  <div key={item.id} className="flex items-center gap-4 p-4">
                    <div className="h-12 w-12 rounded-lg bg-muted flex items-center justify-center shrink-0">
                      <Package className="h-5 w-5 text-muted-foreground" />
                    </div>
                    <div className="flex-1 min-w-0">
                      {item.fileUrl ? (
                        <a href={item.fileUrl} target="_blank" rel="noreferrer" className="font-mono text-sm font-medium text-primary hover:underline truncate inline-block max-w-full">
                          {item.fileName}
                        </a>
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
                        <p className={cn('text-xs font-medium mt-0.5', verdictColor[item.dfmVerdict])}>
                          DFM score: {item.dfmScore}/100
                          {item.dfmVerdict === 'fail' && ' — needs review'}
                        </p>
                      )}
                    </div>
                    <div className="text-right shrink-0">
                      <p className="font-mono font-semibold text-foreground">
                        ₹{(item.totalPrice || 0).toLocaleString()}
                      </p>
                      <p className="text-xs text-muted-foreground">Qty: {item.quantity}</p>
                    </div>
                  </div>
                ))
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
                ₹{(project.totalPrice || 0).toLocaleString()}
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
