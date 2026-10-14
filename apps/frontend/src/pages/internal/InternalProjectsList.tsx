import { useState } from 'react';
import { Link } from 'react-router-dom';
import { FolderKanban, AlertCircle } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useProjectsQuery } from '@/hooks/useInternalData';
import { PageHeader } from '@/components/shared/PageHeader';
import { DataTable, type DataTableColumn } from '@/components/shared/DataTable';
import { StatusBadge } from '@/components/shared/StatusBadge';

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
  /** Content-based name from the backend (lib/projectName.ts rule) */
  displayName?: string;
  customerEmail?: string;
  status: string;
  totalPrice?: number;
  createdAt: string;
  updatedAt: string;
  items: ProjectItem[];
}

const statusLabels: Record<string, string> = {
  configuring: 'Configuring',
  needs_help: 'Needs Help',
  in_review: 'In Review',
  quoted: 'Quoted',
  ordered: 'Ordered',
};

// Parts a customer sent to our engineers, or the server flagged for review.
// Was `dfmVerdict === 'fail'` only, a legacy client value: the server's
// verdicts are consult/block, so #343's flagged parts never showed here.
const REVIEW_VERDICTS = new Set(['consult', 'block', 'fail']);
export function needsEngineers(p: { status: string; items: Array<{ dfmVerdict?: string; helpRequested?: boolean }> }): boolean {
  return (
    p.status === 'needs_help' ||
    p.status === 'in_review' ||
    p.items.some((i) => i.helpRequested || (i.dfmVerdict ? REVIEW_VERDICTS.has(i.dfmVerdict) : false))
  );
}

export default function InternalProjectsList() {
  const { data, isLoading: loading, error: queryError } = useProjectsQuery();
  const projects = (data || []) as Project[];
  const error = queryError ? (queryError as Error).message || 'Failed to load projects' : null;
  const [needsReviewOnly, setNeedsReviewOnly] = useState(false);

  const visible = needsReviewOnly ? projects.filter(needsEngineers) : projects;

  const worstVerdict = (project: Project) =>
    project.items.some((i) => i.dfmVerdict === 'fail')
      ? 'fail'
      : project.items.some((i) => i.dfmVerdict === 'warn')
      ? 'warn'
      : project.items.some((i) => i.dfmVerdict === 'pass')
      ? 'pass'
      : null;

  const columns: DataTableColumn<Project>[] = [
    { key: 'name', header: 'Project', render: (p) => <p className="text-sm font-medium text-foreground">{p.displayName || p.name}</p> },
    { key: 'customer', header: 'Customer', render: (p) => <p className="text-sm text-muted-foreground">{p.customerEmail || '—'}</p> },
    { key: 'status', header: 'Status', render: (p) => <StatusBadge domain="project" status={p.status} /> },
    { key: 'items', header: 'Items', render: (p) => p.items.length },
    {
      key: 'dfm',
      header: 'DFM',
      render: (p) => {
        const verdict = worstVerdict(p);
        if (!verdict) return <span className="text-xs text-muted-foreground">—</span>;
        return (
          <span
            className={cn(
              'text-xs font-medium',
              verdict === 'fail' ? 'text-destructive' : verdict === 'warn' ? 'text-warning' : 'text-success'
            )}
          >
            {verdict === 'fail' ? '⛔ Needs review' : verdict === 'warn' ? '⚠ Warn' : '✓ Pass'}
          </span>
        );
      },
    },
    {
      key: 'total',
      header: 'Total',
      align: 'right',
      // Project.totalPrice (the project-level field) is essentially never
      // populated by the real customer flow -- projectStore.ts's initial
      // create doesn't send it, and nothing else aggregates it after items
      // get priced. The real numbers live per-item; sum those instead.
      // Found live 2026-08-19, confirmed via a direct round-trip against
      // the deployed backend (item totalPrice persists fine, project
      // totalPrice stays null).
      render: (p) => (
        <span className="font-mono font-semibold text-foreground">
          ₹{p.items.reduce((sum, i) => sum + (i.totalPrice || 0), 0).toLocaleString()}
        </span>
      ),
    },
    {
      key: 'updated',
      header: 'Updated',
      render: (p) => <span className="text-sm text-muted-foreground">{new Date(p.updatedAt).toLocaleDateString()}</span>,
    },
    {
      key: 'actions',
      header: '',
      render: (p) => (
        <Link to={`/dashboard/projects/${p.id}`} className="text-primary hover:underline text-sm">
          View
        </Link>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader icon={FolderKanban} title="Projects" subtitle="Customer-submitted projects, including help requests" />

      <div className="flex gap-4">
        <button
          onClick={() => setNeedsReviewOnly((v) => !v)}
          className={cn('btn-secondary', needsReviewOnly && 'bg-destructive/10 text-destructive border-destructive/30')}
        >
          <AlertCircle className="h-4 w-4" />
          Needs Review Only
        </button>
      </div>

      <div className="grid gap-4 sm:grid-cols-5">
        <div className="card-industrial p-4">
          <p className="text-2xl font-bold text-foreground">{projects.length}</p>
          <p className="text-sm text-muted-foreground">Total Projects</p>
        </div>
        {Object.entries(statusLabels).map(([key, label]) => (
          <div key={key} className="card-industrial p-4">
            <p className="text-2xl font-bold text-foreground">
              {
                projects.filter((p) =>
                  key === 'needs_help'
                    // The backend stopped auto-forcing Project.status to
                    // 'needs_help' from a DFM score alone (removed
                    // 2026-09-17, projects.py's _needs_help_override) --
                    // that flag now only ever gets set when a customer
                    // explicitly clicks Get Help (its own dedicated
                    // single-item project). A project a customer never
                    // flagged, but that still has a failing-DFM item, would
                    // otherwise vanish from this count entirely -- fall
                    // back to the same per-item dfmVerdict signal the
                    // "Needs Review Only" toggle above already uses.
                    ? needsEngineers(p)
                    : p.status === key
                ).length
              }
            </p>
            <p className="text-sm text-muted-foreground">{label}</p>
          </div>
        ))}
      </div>

      {!loading && error && (
        <div className="card-industrial p-6 flex items-center gap-3 text-destructive">
          <AlertCircle className="h-5 w-5 shrink-0" />
          <p className="text-sm">{error}</p>
        </div>
      )}

      {!error && (
        <DataTable
          columns={columns}
          data={visible}
          getRowKey={(p) => p.id}
          loading={loading}
          loadingMessage="Loading projects..."
          emptyMessage="No projects yet"
          searchPlaceholder="Search projects..."
          searchKeys={(p) => [p.displayName || p.name, p.customerEmail, p.status]}
        />
      )}
    </div>
  );
}
