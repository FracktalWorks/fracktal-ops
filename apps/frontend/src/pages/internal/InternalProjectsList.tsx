import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  FolderKanban, HelpCircle, Search, Eye, FileCheck, PackageCheck,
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
  quantity: number;
  totalPrice?: number;
  dfmScore?: number;
  dfmVerdict?: string;
}

interface Project {
  id: string;
  name: string;
  customerEmail?: string;
  status: string;
  totalPrice?: number;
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

export default function InternalProjectsList() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading]   = useState(true);
  const [error, setError]       = useState<string | null>(null);
  const [search, setSearch]     = useState('');
  const [needsReviewOnly, setNeedsReviewOnly] = useState(false);

  useEffect(() => {
    const fetchProjects = async () => {
      try {
        setLoading(true);
        const res = await fetch(`${BACKEND}/api/projects/`, {
          headers: getAuthHeaders(),
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        setProjects(data.projects || []);
      } catch (err: any) {
        setError(err.message || 'Failed to load projects');
      } finally {
        setLoading(false);
      }
    };
    fetchProjects();
  }, []);

  const filtered = projects.filter((p) => {
    if (needsReviewOnly && !p.items.some((i) => i.dfmVerdict === 'fail')) return false;
    if (!search) return true;
    const s = search.toLowerCase();
    return (
      p.name.toLowerCase().includes(s) ||
      p.customerEmail?.toLowerCase().includes(s) ||
      p.status.toLowerCase().includes(s)
    );
  });

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="animate-fade-in">
          <div className="flex items-center gap-3 mb-1">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <FolderKanban className="h-5 w-5 text-primary" />
            </div>
            <h1 className="text-3xl font-bold text-foreground">Projects</h1>
          </div>
          <p className="text-muted-foreground ml-[52px]">
            Customer-submitted projects, including help requests
          </p>
        </div>
      </div>

      {/* Filters */}
      <div className="flex gap-4">
        <div className="flex-1 relative">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search projects..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="input-field pl-10"
          />
        </div>
        <button
          onClick={() => setNeedsReviewOnly((v) => !v)}
          className={cn('btn-secondary', needsReviewOnly && 'bg-destructive/10 text-destructive border-destructive/30')}
        >
          <AlertCircle className="h-4 w-4" />
          Needs Review Only
        </button>
      </div>

      {/* Stats */}
      <div className="grid gap-4 sm:grid-cols-5">
        <div className="card-industrial p-4">
          <p className="text-2xl font-bold text-foreground">{projects.length}</p>
          <p className="text-sm text-muted-foreground">Total Projects</p>
        </div>
        {Object.entries(statusConfig).map(([key, cfg]) => (
          <div key={key} className="card-industrial p-4">
            <p className="text-2xl font-bold text-foreground">
              {projects.filter((p) => p.status === key).length}
            </p>
            <p className="text-sm text-muted-foreground">{cfg.label}</p>
          </div>
        ))}
      </div>

      {/* Loading / Error */}
      {loading && (
        <div className="card-industrial p-12 flex items-center justify-center gap-3 text-muted-foreground">
          <Loader2 className="h-5 w-5 animate-spin" />
          Loading projects...
        </div>
      )}

      {!loading && error && (
        <div className="card-industrial p-6 flex items-center gap-3 text-destructive">
          <AlertCircle className="h-5 w-5 shrink-0" />
          <p className="text-sm">{error}</p>
        </div>
      )}

      {/* Projects Table */}
      {!loading && !error && (
        <div className="card-industrial overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Project</th>
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Customer</th>
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Status</th>
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Items</th>
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">DFM</th>
                  <th className="text-right p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Total</th>
                  <th className="text-left p-4 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Updated</th>
                  <th className="p-4"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {filtered.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="p-8 text-center text-muted-foreground text-sm">
                      {search || needsReviewOnly ? 'No projects match your filters' : 'No projects yet'}
                    </td>
                  </tr>
                ) : (
                  filtered.map((project, index) => {
                    const sc = statusConfig[project.status] || statusConfig.configuring;
                    const StatusIcon = sc.icon;
                    const worstVerdict = project.items.some((i) => i.dfmVerdict === 'fail')
                      ? 'fail'
                      : project.items.some((i) => i.dfmVerdict === 'warn')
                      ? 'warn'
                      : project.items.some((i) => i.dfmVerdict === 'pass')
                      ? 'pass'
                      : null;
                    return (
                      <tr
                        key={project.id}
                        className="hover:bg-muted/30 transition-colors animate-fade-in"
                        style={{ animationDelay: `${index * 30}ms` }}
                      >
                        <td className="p-4">
                          <p className="text-sm font-medium text-foreground">{project.name}</p>
                        </td>
                        <td className="p-4">
                          <p className="text-sm text-muted-foreground">{project.customerEmail || '—'}</p>
                        </td>
                        <td className="p-4">
                          <span className={cn(
                            'inline-flex items-center gap-1 px-2 py-1 rounded-full text-xs font-medium',
                            sc.color
                          )}>
                            <StatusIcon className="h-3 w-3" />
                            {sc.label}
                          </span>
                        </td>
                        <td className="p-4">
                          <p className="text-sm text-foreground">{project.items.length}</p>
                        </td>
                        <td className="p-4">
                          {worstVerdict ? (
                            <span className={cn(
                              'text-xs font-medium',
                              worstVerdict === 'fail' ? 'text-destructive'
                                : worstVerdict === 'warn' ? 'text-amber-500' : 'text-success'
                            )}>
                              {worstVerdict === 'fail' ? '⛔ Needs review' : worstVerdict === 'warn' ? '⚠ Warn' : '✓ Pass'}
                            </span>
                          ) : (
                            <span className="text-xs text-muted-foreground">—</span>
                          )}
                        </td>
                        <td className="p-4 text-right">
                          <p className="font-mono font-semibold text-foreground">
                            ₹{(project.totalPrice || 0).toLocaleString()}
                          </p>
                        </td>
                        <td className="p-4">
                          <p className="text-sm text-muted-foreground">
                            {new Date(project.updatedAt).toLocaleDateString()}
                          </p>
                        </td>
                        <td className="p-4">
                          <Link
                            to={`/internal/projects/${project.id}`}
                            className="text-primary hover:underline text-sm"
                          >
                            View
                          </Link>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
