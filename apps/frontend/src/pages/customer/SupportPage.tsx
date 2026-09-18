import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  HelpCircle,
  Clock,
  CheckCircle,
  MessageSquare,
  Package,
  AlertCircle,
  ArrowRight,
  Search,
  FileText,
  RefreshCw,
  FolderOpen,
  ShieldCheck,
  ChevronRight,
  User,
  Sparkles,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { useProjectStore, type SavedProject } from '@/store/projectStore';
import { useCustomerAuthStore } from '@/store/authStore';
import { getAuthHeaders } from '@/lib/api';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

type SupportTab = 'all' | 'needs_help' | 'in_review' | 'quoted';

export default function SupportPage() {
  const navigate = useNavigate();
  const { projects, setActiveSessionProject } = useProjectStore();
  const { user, isAuthenticated } = useCustomerAuthStore();

  const [activeTab, setActiveTab] = useState<SupportTab>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [loading, setLoading] = useState(false);

  // A project only ever gets status 'needs_help' today from an explicit
  // Get Help click (its own dedicated single-item project) -- the backend's
  // blanket DFM-score auto-flag was removed 2026-09-17
  // (projects.py's _needs_help_override). `helpRequested` on an item is a
  // client-only hint that never round-trips through the backend (no such
  // Prisma column), so it only reflects the current, not-yet-refreshed
  // session -- dfmVerdict/dfmScore are the real persisted-and-refetched
  // signal, so they're what a project reopened later or fetched fresh
  // still needs to fall back on.
  const isProjectPending = (p: SavedProject) =>
    p.status === 'needs_help' ||
    p.items?.some((item: any) => item.helpRequested || item.dfmVerdict === 'fail');

  // Filter projects/tickets that have requested support
  const supportTickets = projects.filter((p) => isProjectPending(p) || p.status === 'in_review');

  const filteredTickets = supportTickets.filter((ticket) => {
    const matchesTab =
      activeTab === 'all'
        ? true
        : activeTab === 'needs_help'
          ? isProjectPending(ticket)
          : activeTab === 'in_review'
            ? ticket.status === 'in_review'
            : activeTab === 'quoted'
              ? ticket.status === 'quoted'
              : true;

    const matchesSearch =
      searchQuery === '' ||
      ticket.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      ticket.items?.some((i) => i.fileName.toLowerCase().includes(searchQuery.toLowerCase())) ||
      ticket.notes?.toLowerCase().includes(searchQuery.toLowerCase());

    return matchesTab && matchesSearch;
  });

  const pendingCount = supportTickets.filter((t) => isProjectPending(t)).length;
  const inReviewCount = supportTickets.filter((t) => t.status === 'in_review').length;
  const quotedCount = supportTickets.filter((t) => t.status === 'quoted').length;

  const handleOpenProject = (projectId: string, itemId?: string) => {
    setActiveSessionProject(projectId);
    if (itemId) {
      navigate(`/?selectedItemId=${itemId}`);
    } else {
      navigate('/');
    }
  };

  return (
    <div className="max-w-5xl mx-auto space-y-6">
      {/* Header */}
      <div className="animate-fade-in">
        <div className="flex items-center justify-between mb-1">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-amber-500/10 border border-amber-500/20">
              <HelpCircle className="h-5 w-5 text-amber-400" />
            </div>
            <div>
              <h1 className="text-2xl sm:text-3xl font-extrabold text-foreground tracking-tight">
                Support Requests & Tickets
              </h1>
            </div>
          </div>
          <button
            onClick={() => {
              /* Sync or refresh */
            }}
            className="px-3 py-1.5 rounded-xl border border-border bg-card hover:bg-secondary text-xs font-semibold transition-colors flex items-center gap-1.5"
          >
            <RefreshCw className="h-3.5 w-3.5 text-muted-foreground" />
            Refresh
          </button>
        </div>
        <p className="text-xs sm:text-sm text-muted-foreground ml-[52px]">
          Track engineering reviews, custom material inquiries, and support requests submitted for your components.
        </p>
      </div>

      {/* Guest Warning if not logged in */}
      {!isAuthenticated && (
        <div className="flex items-start gap-3 rounded-2xl border border-amber-500/30 bg-amber-500/5 p-4 text-xs">
          <AlertCircle className="h-5 w-5 text-amber-400 shrink-0 mt-0.5" />
          <div className="space-y-1">
            <p className="font-bold text-amber-400">Sign in to view saved tickets</p>
            <p className="text-muted-foreground">
              Support requests raised while signed in are automatically linked to your account and synced with our engineering team.
            </p>
            <button
              onClick={() => navigate('/login')}
              className="mt-2 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-500 text-black font-semibold text-xs transition-colors hover:bg-amber-400"
            >
              Sign In Now
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      )}

      {/* Metric Cards */}
      <div className="grid gap-4 sm:grid-cols-4">
        <div className="rounded-2xl bg-card border border-border p-4 shadow-sm hover:border-primary/50 transition-colors">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-xl bg-amber-500/15 flex items-center justify-center shrink-0 border border-amber-500/20">
              <Clock className="h-5 w-5 text-amber-400" />
            </div>
            <div>
              <p className="text-xl font-bold text-foreground font-mono">{pendingCount}</p>
              <p className="text-xs font-semibold text-muted-foreground">Pending Review</p>
            </div>
          </div>
        </div>

        <div className="rounded-2xl bg-card border border-border p-4 shadow-sm hover:border-primary/50 transition-colors">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-xl bg-blue-500/15 flex items-center justify-center shrink-0 border border-blue-500/20">
              <MessageSquare className="h-5 w-5 text-blue-400" />
            </div>
            <div>
              <p className="text-xl font-bold text-foreground font-mono">{inReviewCount}</p>
              <p className="text-xs font-semibold text-muted-foreground">In Engineering Review</p>
            </div>
          </div>
        </div>

        <div className="rounded-2xl bg-card border border-border p-4 shadow-sm hover:border-primary/50 transition-colors">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-xl bg-emerald-500/15 flex items-center justify-center shrink-0 border border-emerald-500/20">
              <ShieldCheck className="h-5 w-5 text-emerald-400" />
            </div>
            <div>
              <p className="text-xl font-bold text-foreground font-mono">{quotedCount}</p>
              <p className="text-xs font-semibold text-muted-foreground">Quoted / Responded</p>
            </div>
          </div>
        </div>

        <div className="rounded-2xl bg-card border border-border p-4 shadow-sm hover:border-primary/50 transition-colors">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-xl bg-primary/15 flex items-center justify-center shrink-0 border border-primary/20">
              <HelpCircle className="h-5 w-5 text-primary" />
            </div>
            <div>
              <p className="text-xl font-bold text-foreground font-mono">{supportTickets.length}</p>
              <p className="text-xs font-semibold text-muted-foreground">Total Tickets</p>
            </div>
          </div>
        </div>
      </div>

      {/* Tabs & Search */}
      <div className="flex flex-col sm:flex-row items-center justify-between gap-4 pt-2">
        <div className="flex items-center gap-1.5 p-1 rounded-xl bg-secondary/60 border border-border/60 w-full sm:w-auto">
          {(
            [
              { id: 'all', label: `All (${supportTickets.length})` },
              { id: 'needs_help', label: `Pending (${pendingCount})` },
              { id: 'in_review', label: `In Review (${inReviewCount})` },
              { id: 'quoted', label: `Quoted (${quotedCount})` },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={cn(
                'px-3 py-1.5 rounded-lg text-xs font-semibold transition-all',
                activeTab === tab.id
                  ? 'bg-card text-foreground shadow-sm border border-border/40 font-bold'
                  : 'text-muted-foreground hover:text-foreground'
              )}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="relative w-full sm:w-64">
          <Search className="h-4 w-4 absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search tickets or parts..."
            className="w-full pl-9 pr-3 py-1.5 bg-secondary/60 border border-border rounded-xl text-xs text-foreground placeholder:text-muted-foreground/60 focus:outline-none focus:ring-2 focus:ring-primary"
          />
        </div>
      </div>

      {/* Tickets List */}
      {filteredTickets.length === 0 ? (
        <div className="py-12 text-center rounded-3xl bg-card border border-border p-8 shadow-sm">
          <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-secondary border border-border mx-auto mb-4">
            <HelpCircle className="h-8 w-8 text-muted-foreground" />
          </div>
          <h3 className="text-lg font-bold text-foreground mb-1">No Support Tickets Found</h3>
          <p className="text-xs text-muted-foreground max-w-sm mx-auto mb-6">
            {searchQuery
              ? 'No tickets match your search query.'
              : 'You have not raised any support requests yet. Use "Get Help" on any component card to submit a technical review request.'}
          </p>
          <Link
            to="/"
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-primary hover:bg-primary/90 text-primary-foreground font-semibold text-xs transition-all shadow-glow"
          >
            <FolderOpen className="h-4 w-4" />
            <span>Go to Upload & Workspace</span>
          </Link>
        </div>
      ) : (
        <div className="space-y-4">
          {filteredTickets.map((ticket) => {
            const itemsWithHelpFlag = ticket.items?.filter((i: any) => i.helpRequested);
            const helpItems = itemsWithHelpFlag && itemsWithHelpFlag.length > 0 ? itemsWithHelpFlag : ticket.items;
            const formattedDate = new Date(ticket.savedAt).toLocaleDateString('en-IN', {
              day: 'numeric',
              month: 'short',
              year: 'numeric',
            });

            return (
              <div
                key={ticket.id}
                className="rounded-2xl bg-card border border-border overflow-hidden shadow-card hover:border-primary/40 transition-all duration-300"
              >
                {/* Ticket Header */}
                <div className="p-4 sm:p-5 border-b border-border/50 bg-secondary/20 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2.5">
                      <span className="font-mono font-bold text-sm text-foreground">
                        {ticket.name}
                      </span>
                      <span
                        className={cn(
                          'px-2.5 py-0.5 rounded-full text-[11px] font-bold border flex items-center gap-1.5',
                          ticket.status === 'needs_help'
                            ? 'bg-amber-500/10 text-amber-400 border-amber-500/20'
                            : ticket.status === 'in_review'
                              ? 'bg-blue-500/10 text-blue-400 border-blue-500/20'
                              : ticket.status === 'quoted'
                                ? 'bg-violet-500/10 text-violet-400 border-violet-500/20'
                                : 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
                        )}
                      >
                        <Clock className="h-3 w-3" />
                        {ticket.status === 'needs_help'
                          ? 'Pending Review'
                          : ticket.status === 'in_review'
                            ? 'In Engineering Review'
                            : ticket.status === 'quoted'
                              ? 'Quoted by Team'
                              : 'Resolved'}
                      </span>
                    </div>
                    <p className="text-[11px] text-muted-foreground flex items-center gap-2">
                      <span>Submitted on {formattedDate}</span>
                      {ticket.customerEmail && (
                        <>
                          <span>•</span>
                          <span>{ticket.customerEmail}</span>
                        </>
                      )}
                    </p>
                  </div>

                  <div className="flex items-center gap-2 w-full sm:w-auto justify-end">
                    <button
                      onClick={() => handleOpenProject(ticket.id)}
                      className="px-3 py-1.5 rounded-xl border border-border bg-secondary hover:bg-secondary/80 text-foreground text-xs font-semibold transition-colors flex items-center gap-1.5"
                    >
                      <FolderOpen className="h-3.5 w-3.5 text-primary" />
                      <span>Open Workspace</span>
                    </button>

                    {ticket.status === 'quoted' && (
                      <button
                        onClick={() => navigate('/quotes')}
                        className="px-3 bg-violet-600 hover:bg-violet-500 text-white py-1.5 rounded-xl text-xs font-semibold transition-all shadow-sm flex items-center gap-1.5"
                      >
                        <FileText className="h-3.5 w-3.5" />
                        <span>View Quote</span>
                      </button>
                    )}
                  </div>
                </div>

                {/* Ticket Details & Components */}
                <div className="p-4 sm:p-5 space-y-4">
                  {/* Customer Notes */}
                  {ticket.notes && (
                    <div className="rounded-xl bg-amber-500/5 border border-amber-500/20 p-3.5 space-y-1 text-xs">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-amber-400 flex items-center gap-1">
                        <MessageSquare className="h-3 w-3" />
                        Customer Support Details
                      </span>
                      <p className="text-foreground leading-relaxed font-medium">
                        "{ticket.notes}"
                      </p>
                    </div>
                  )}

                  {/* Internal Response Box */}
                  <div className="rounded-xl bg-secondary/40 border border-border p-3.5 space-y-1.5 text-xs">
                    <span className="text-[10px] font-bold uppercase tracking-wider text-primary flex items-center gap-1">
                      <Sparkles className="h-3 w-3 text-primary" />
                      Internal Engineering Status & Notes
                    </span>
                    <p className="text-muted-foreground leading-relaxed">
                      {ticket.status === 'needs_help'
                        ? 'Your request has been logged and assigned to our engineering support queue. A representative will review your STL geometries and material specs shortly.'
                        : ticket.status === 'in_review'
                          ? 'Our manufacturing team is actively performing full DFM & slicer analysis for your requested components.'
                          : ticket.status === 'quoted'
                            ? 'Engineering review complete! A customized quote has been generated and sent to your account.'
                            : 'This support request has been completed.'}
                    </p>
                  </div>

                  {/* Components List */}
                  <div className="space-y-2 pt-1">
                    <span className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground">
                      Components ({helpItems.length})
                    </span>

                    <div className="grid grid-cols-1 gap-2.5">
                      {helpItems.map((item: any, idx: number) => (
                        <div
                          key={item.id || idx}
                          onClick={() => handleOpenProject(ticket.id, item.id)}
                          className="flex items-center justify-between p-3 rounded-xl bg-secondary/30 border border-border/60 hover:border-primary/40 cursor-pointer transition-all text-xs group"
                        >
                          <div className="flex items-center gap-3 overflow-hidden">
                            <div className="h-8 w-8 rounded-lg bg-primary/10 flex items-center justify-center shrink-0 border border-primary/20">
                              <Package className="h-4 w-4 text-primary" />
                            </div>
                            <div className="truncate">
                              <p className="font-bold text-foreground truncate group-hover:text-primary transition-colors">
                                {item.fileName}
                              </p>
                              <p className="text-[11px] text-muted-foreground">
                                {item.processName || 'FDM'} • {item.materialName || 'PLA'} • {item.color || 'White'} ({item.infillPercent ?? 20}% Infill)
                              </p>
                            </div>
                          </div>

                          <div className="flex items-center gap-3 shrink-0">
                            {item.helpRequested && (
                              <span className="px-2 py-0.5 rounded-md text-[10px] font-bold bg-amber-500/10 text-amber-400 border border-amber-500/20">
                                Help Requested
                              </span>
                            )}
                            {item.quantity && (
                              <span className="font-mono text-[11px] font-semibold text-muted-foreground bg-secondary px-2 py-0.5 rounded-md border border-border">
                                ×{item.quantity}
                              </span>
                            )}
                            {item.totalPrice && (
                              <span className="font-mono font-bold text-foreground">
                                ₹{item.totalPrice.toLocaleString('en-IN')}
                              </span>
                            )}
                            <ChevronRight className="h-4 w-4 text-muted-foreground/60 group-hover:text-primary transition-colors" />
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
