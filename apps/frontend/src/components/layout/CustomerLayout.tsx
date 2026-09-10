import { useState, useEffect, useMemo } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { cn } from '@/lib/utils';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useProjectStore } from '@/store/projectStore';
import { buildProjectDropdownOptions } from '@/lib/projectDropdownUtils';
import { useCustomerAuthStore } from '@/store/authStore';
import { toast } from '@/hooks/use-toast';
import { getAuthHeaders } from '@/lib/api';
import { guestOrderIdsQueryParam } from '@/lib/guestOrders';
import { BrandLogo } from '@/components/layout/BrandLogo';
import { TopNavbar } from '@/components/layout/TopNavbar';
import {
  Upload,
  Package,
  ChevronLeft,
  ChevronRight,
  Hexagon,
  FolderOpen,
  Folder,
  FolderKanban,
  ChevronDown,
  ChevronUp,
  X,
  Plus,
  Trash2,
  Pencil,
  Check,
  FileText,
  User,
  LogOut,
  LogIn,
  HelpCircle,
} from 'lucide-react';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Sheet, SheetContent } from '@/components/ui/sheet';

const customerNavItems = [
  { icon: Upload, label: 'Upload', path: '/' },
  { icon: FileText, label: 'My Quotes', path: '/quotes' },
  { icon: Package, label: 'My Orders', path: '/orders' },
];


export function CustomerLayout() {
  const [collapsed, setCollapsed] = useState(false);
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const { cart, removeFileFromJob } = useCustomerJobStore();
  const {
    projects,
    removeProject,
    deleteFromBackend,
    addProject,
    setActiveSessionProject,
    updateProject,
    patchBackend,
    activeSessionProjectId,
  } = useProjectStore();

  const projectOptions = useMemo(() => buildProjectDropdownOptions(projects), [projects]);

  const [expandedProjects, setExpandedProjects] = useState<Record<string, boolean>>({});
  const [editingProjectId, setEditingProjectId] = useState<string | null>(null);
  const [editProjectName, setEditProjectName] = useState('');
  const [projectToDelete, setProjectToDelete] = useState<string | null>(null);
  const [getQuoteExpanded, setGetQuoteExpanded] = useState(true);
  const [partToDelete, setPartToDelete] = useState<{ projectId: string; itemId: string; itemName: string } | null>(null);

  const [quotes, setQuotes] = useState<any[]>([]);

  const handleLogout = () => {
    logout();
    useCustomerJobStore.getState().clearJob();
    useProjectStore.getState().clearProjects();
    setActiveSessionProject(null);
    localStorage.removeItem('fracktal-guest-orders');
    navigate('/');
  };

  const fetchQuotesCount = async () => {
    try {
      const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';
      const res = await fetch(
        `${BACKEND}/api/customers/orders/all?status_filter=confirmed&limit=200${guestOrderIdsQueryParam()}`,
        { headers: getAuthHeaders() },
      );
      if (res.ok) {
        const data = await res.json();
        setQuotes(data.orders || []);
      }
    } catch (err) {
      console.warn('Failed to fetch confirmed orders count for sidebar badge:', err);
    }
  };

  useEffect(() => {
    fetchQuotesCount();
  }, [location.pathname]);

  const toggleProjectExpand = (projectId: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setExpandedProjects((prev) => ({
      ...prev,
      [projectId]: !prev[projectId],
    }));
  };

  const handleProjectClick = (projectId: string) => {
    const proj = projects.find((p) => p.id === projectId);
    if (proj?.status === 'ordered') {
      toast({
        title: 'Project Already Ordered',
        description: 'This project has already been ordered. View order details in Orders.',
      });
      navigate('/orders');
      return;
    }
    setActiveSessionProject(projectId);
    setExpandedProjects((prev) => ({
      ...prev,
      [projectId]: true,
    }));
    navigate('/');
  };

  const handlePartClick = (projectId: string, partId: string) => {
    const proj = projects.find((p) => p.id === projectId);
    if (proj?.status === 'ordered') {
      toast({
        title: 'Project Already Ordered',
        description: 'This project has already been ordered. View order details in Orders.',
      });
      navigate('/orders');
      return;
    }
    setActiveSessionProject(projectId);
    navigate(`/?selectedItemId=${partId}`);
  };

  const handleCreateProject = () => {
    const newId = addProject({
      status: 'configuring',
      items: [],
      totalPrice: 0,
    });
    setActiveSessionProject(newId);
    useCustomerJobStore.getState().clearJob();
    setExpandedProjects((prev) => ({
      ...prev,
      [newId]: true,
    }));
    navigate('/');
  };

  const handleSaveProjectName = (projectId: string) => {
    if (editProjectName.trim()) {
      updateProject(projectId, { name: editProjectName.trim() });
    }
    setEditingProjectId(null);
  };

  const handleDeleteItem = (projectId: string, itemId: string, itemName: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setPartToDelete({ projectId, itemId, itemName });
  };

  const executeDeleteItem = async (projectId: string, itemId: string) => {
    const proj = projects.find((p) => p.id === projectId);
    if (!proj) return;

    const updatedItems = proj.items.filter((item) => item.id !== itemId);
    const updatedTotalPrice = updatedItems.reduce((sum, item) => sum + (item.totalPrice || 0), 0);

    if (activeSessionProjectId === projectId) {
      removeFileFromJob(itemId);
    } else {
      updateProject(projectId, {
        items: updatedItems,
        totalPrice: updatedTotalPrice,
      });
      if (proj.backendId) {
        try {
          await patchBackend(projectId, {
            items: updatedItems.map((item) => ({
              fileName: item.fileName,
              fileUrl: item.fileUrl,
              materialName: item.materialName,
              processName: item.processName,
              applicationCategory: item.applicationCategory,
              subApplication: item.subApplication,
              color: item.color,
              infillPercent: item.infillPercent,
              quantity: item.quantity,
              unitPrice: item.unitPrice,
              totalPrice: item.totalPrice,
            })),
            totalPrice: updatedTotalPrice,
          });
        } catch (err) {
          console.warn('Failed to sync item deletion to backend:', err);
        }
      }
    }
  };

  const { isAuthenticated, user, logout } = useCustomerAuthStore();

  const supportCount = projects.filter(
    (p) => p.status === 'needs_help' || p.status === 'in_review' || p.items?.some((i) => i.helpRequested)
  ).length;

  const renderSidebarContent = () => (
    <>
      {/* Clickable Logo to Toggle Collapse */}
        <div
          onClick={() => setCollapsed(!collapsed)}
          title={collapsed ? "Click to expand sidebar" : "Click to collapse sidebar"}
          className="relative flex h-24 items-center justify-center border-b border-sidebar-border px-3 cursor-pointer hover:bg-sidebar-accent/50 transition-colors duration-200 select-none group/logo"
        >
          <div className="flex-1 overflow-visible flex items-center justify-center">
            <BrandLogo collapsed={collapsed} portalTitle="Customer Portal" />
          </div>
        </div>

        {/* Navigation */}
        <nav className="flex-1 space-y-1 p-3 overflow-y-auto overflow-x-hidden">
          {/* 1. Get Quote Expandable Item */}
          <div className="space-y-1">
            <div
              className={cn(
                'group flex items-center justify-between rounded-lg text-sm transition-all',
                location.pathname === '/'
                  ? 'bg-sidebar-accent text-sidebar-accent-foreground font-semibold border border-sidebar-border/30'
                  : 'text-muted-foreground hover:bg-sidebar-accent/50 hover:text-foreground border border-transparent'
              )}
            >
              <NavLink
                to="/"
                onClick={() => {
                  // Keep active session intact, just navigate back to '/' page
                }}
                className={cn(
                  'flex flex-1 items-center px-3 py-2 text-sm',
                  collapsed && 'justify-center px-2'
                )}
              >
                <div className="flex items-center">
                  <Upload className="h-5 w-5 shrink-0" />
                  {!collapsed && (
                    <span className="ml-3 transition-all duration-300 whitespace-nowrap">
                      Upload
                    </span>
                  )}
                </div>
              </NavLink>

              {/* Chevron & Add Project buttons (only if not collapsed) */}
              {!collapsed && (
                <div className="flex items-center gap-1 pr-2 shrink-0">
                  <button
                    onClick={handleCreateProject}
                    className="p-1 rounded hover:bg-sidebar-accent text-muted-foreground/60 hover:text-foreground transition-opacity"
                    title="Create Project"
                  >
                    <Plus className="h-3.5 w-3.5" />
                  </button>
                  <button
                    onClick={() => setGetQuoteExpanded((v) => !v)}
                    className="p-1 rounded hover:bg-sidebar-accent text-muted-foreground/60 hover:text-foreground"
                  >
                    {getQuoteExpanded ? (
                      <ChevronDown className="h-3.5 w-3.5" />
                    ) : (
                      <ChevronRight className="h-3.5 w-3.5" />
                    )}
                  </button>
                </div>
              )}
            </div>

            {/* Collapsed + button */}
            {collapsed && (
              <div className="flex justify-center py-1">
                <button
                  onClick={handleCreateProject}
                  className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:bg-sidebar-accent hover:text-foreground transition-all"
                  title="Create Project"
                >
                  <Plus className="h-4 w-4" />
                </button>
              </div>
            )}

            {/* Sub-projects list under Get Quote */}
            {getQuoteExpanded && (
              <div className={cn('space-y-1', !collapsed && 'pl-4 border-l border-sidebar-border/30 ml-5 mt-1 mb-2')}>
                {/* Empty State placeholder */}
                {!collapsed && projectOptions.length === 0 && (
                  <div className="px-4 py-2 text-[11px] text-muted-foreground/60 italic">
                    No projects. Click + to start.
                  </div>
                )}

                {/* Projects tree */}
                {projectOptions.map((opt) => {
                  const project = opt.project;
                  const displayName = /^Project \d+$/i.test(project.name) ? opt.label : project.name;
                  const isProjectActive = activeSessionProjectId === project.id;
                  const isExpanded = expandedProjects[project.id] ?? false;
                  const folderColor =
                    project.status === 'ordered'
                      ? 'text-emerald-400'
                      : project.status === 'quoted'
                        ? 'text-violet-400'
                        : project.status === 'in_review'
                          ? 'text-blue-400'
                          : 'text-amber-400';

                  return (
                    <div key={project.id} className="space-y-0.5">
                      {/* Project Folder Row */}
                      <div
                        onClick={() => handleProjectClick(project.id)}
                        className={cn(
                          'group flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs transition-all cursor-pointer border border-transparent',
                          isProjectActive
                            ? 'bg-sidebar-accent/80 text-foreground font-semibold border-sidebar-border/50 shadow-sm'
                            : 'text-muted-foreground hover:bg-sidebar-accent/40 hover:text-foreground',
                          collapsed && 'justify-center px-2'
                        )}
                        title={collapsed ? `${displayName} (${project.items.length} parts)` : undefined}
                      >
                        {/* Left side: Chevron (only if not collapsed) */}
                        {!collapsed && (
                          <button
                            onClick={(e) => toggleProjectExpand(project.id, e)}
                            className="p-0.5 rounded hover:bg-sidebar-accent transition-colors shrink-0 mr-0.5 text-muted-foreground/60 hover:text-foreground"
                          >
                            {isExpanded ? (
                              <ChevronDown className="h-3 w-3" />
                            ) : (
                              <ChevronRight className="h-3 w-3" />
                            )}
                          </button>
                        )}

                        {/* Folder Icon */}
                        {isExpanded && !collapsed ? (
                          <FolderOpen className={cn('h-4 w-4 shrink-0', folderColor)} />
                        ) : (
                          <Folder className={cn('h-4 w-4 shrink-0', folderColor)} />
                        )}

                        {/* Project Name / Editing Input */}
                        {!collapsed && (
                          <div className="flex-1 min-w-0 flex items-center justify-between">
                            {editingProjectId === project.id ? (
                              <div className="flex items-center gap-1 flex-1 min-w-0" onClick={(e) => e.stopPropagation()}>
                                <input
                                  autoFocus
                                  value={editProjectName}
                                  onChange={(e) => setEditProjectName(e.target.value)}
                                  onKeyDown={(e) => {
                                    if (e.key === 'Enter') handleSaveProjectName(project.id);
                                    if (e.key === 'Escape') setEditingProjectId(null);
                                  }}
                                  className="flex-1 min-w-0 bg-input border border-primary/50 rounded px-1.5 py-0.5 text-xs text-foreground focus:outline-none"
                                />
                                <button
                                  onClick={() => handleSaveProjectName(project.id)}
                                  className="text-emerald-400 hover:text-emerald-300 transition-colors shrink-0"
                                >
                                  <Check className="h-3.5 w-3.5" />
                                </button>
                                <button
                                  onClick={() => setEditingProjectId(null)}
                                  className="text-muted-foreground hover:text-foreground transition-colors shrink-0"
                                >
                                  <X className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            ) : (
                              <>
                                <span className="font-medium truncate leading-none py-1">
                                  {displayName}
                                </span>

                                {/* Hover actions & Muted badge */}
                                <div className="flex items-center gap-1.5 shrink-0 ml-1">
                                  <button
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      setEditingProjectId(project.id);
                                      setEditProjectName(project.name);
                                    }}
                                    className="opacity-0 group-hover:opacity-100 transition-opacity p-0.5 rounded text-muted-foreground/60 hover:text-foreground hover:bg-sidebar-accent"
                                    title="Rename project"
                                  >
                                    <Pencil className="h-3 w-3" />
                                  </button>
                                  <button
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      setProjectToDelete(project.id);
                                    }}
                                    className="opacity-0 group-hover:opacity-100 transition-opacity p-0.5 rounded text-muted-foreground/60 hover:text-destructive hover:bg-sidebar-accent"
                                    title="Delete project"
                                  >
                                    <Trash2 className="h-3 w-3" />
                                  </button>
                                  <span className="text-[9px] font-mono px-1.5 py-0.5 rounded bg-secondary text-secondary-foreground group-hover:opacity-0 transition-opacity">
                                    {project.items?.length || 0}
                                  </span>
                                </div>
                              </>
                            )}
                          </div>
                        )}

                        {/* Tooltip when sidebar collapsed */}
                        {collapsed && (
                          <div className="absolute left-full ml-2 px-2 py-1 bg-popover text-popover-foreground text-xs rounded-md opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none whitespace-nowrap z-50 shadow-lg border border-border">
                            {displayName} ({project.items?.length || 0} parts)
                          </div>
                        )}
                      </div>

                      {/* Nested Parts List (ClickUp Style) */}
                      {isExpanded && !collapsed && project.items.length > 0 && (
                        <div className="pl-6 ml-5 border-l border-sidebar-border/30 mt-1 mb-2 space-y-1 animate-in fade-in slide-in-from-top-1 duration-150">
                          {project.items.map((item, itemIdx) => {
                            const partId = item.id;
                            return (
                              <div
                                key={partId || itemIdx}
                                onClick={() => handlePartClick(project.id, partId || '')}
                                className="group/item flex items-center gap-1.5 py-1 px-2 rounded hover:bg-sidebar-accent/20 text-muted-foreground hover:text-foreground transition-all cursor-pointer"
                              >
                                <FileText className="h-3.5 w-3.5 text-muted-foreground/50 shrink-0" />
                                <span className="truncate flex-1 font-mono text-[10px]">
                                  {item.fileName}
                                </span>

                                {/* Remove Part Action */}
                                <button
                                  onClick={(e) => handleDeleteItem(project.id, partId || '', item.fileName, e)}
                                  className="opacity-0 group-hover/item:opacity-100 transition-opacity p-0.5 rounded text-muted-foreground/50 hover:text-destructive hover:bg-sidebar-accent shrink-0"
                                  title="Remove part from project"
                                >
                                  <X className="h-3 w-3" />
                                </button>
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* My Projects NavLink */}
          <div className="pt-3">
            <div className="sidebar-divider mx-3 mb-3" />
            <NavLink
              to="/projects"
              className={({ isActive }) =>
                cn(
                  'nav-item group relative flex items-center justify-between',
                  isActive && 'nav-item-active',
                  collapsed && 'justify-center px-2'
                )
              }
            >
              <div className="flex items-center">
                <FolderOpen className="h-5 w-5 shrink-0" />
                {!collapsed && (
                  <span className="transition-all duration-300 whitespace-nowrap ml-3">
                    My Projects
                  </span>
                )}
              </div>
              {!collapsed && projects.length > 0 && (
                <span className="bg-amber-500/10 text-amber-400 border border-amber-500/20 font-mono text-[10px] font-bold px-1.5 py-0.5 rounded-full shrink-0 mr-2">
                  {projects.length}
                </span>
              )}
              {collapsed && (
                <div className="absolute left-full ml-2 px-2 py-1 bg-popover text-popover-foreground text-sm rounded-md opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none whitespace-nowrap z-50 shadow-lg border border-border">
                  My Projects ({projects.length})
                </div>
              )}
            </NavLink>
          </div>

          {/* Support Requests NavLink */}
          <div className="pt-2">
            <NavLink
              to="/support"
              className={({ isActive }) =>
                cn(
                  'nav-item group relative flex items-center justify-between',
                  isActive && 'nav-item-active',
                  collapsed && 'justify-center px-2'
                )
              }
            >
              <div className="flex items-center">
                <div className="relative">
                  <HelpCircle className="h-5 w-5 shrink-0" />
                  {supportCount > 0 && (
                    <span className="absolute -top-1 -right-1 flex h-2 w-2">
                      <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-amber-400 opacity-75"></span>
                      <span className="relative inline-flex rounded-full h-2 w-2 bg-amber-400"></span>
                    </span>
                  )}
                </div>
                {!collapsed && (
                  <span className="transition-all duration-300 whitespace-nowrap ml-3">
                    Support Requests
                  </span>
                )}
              </div>

              {!collapsed && supportCount > 0 && (
                <span className="bg-amber-500/10 text-amber-400 border border-amber-500/20 font-mono text-[10px] font-bold px-1.5 py-0.5 rounded-full shrink-0 mr-2">
                  {supportCount}
                </span>
              )}

              {/* Tooltip for collapsed state */}
              {collapsed && (
                <div className="absolute left-full ml-2 px-2 py-1 bg-popover text-popover-foreground text-sm rounded-md opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none whitespace-nowrap z-50 shadow-lg border border-border">
                  Support Requests ({supportCount})
                </div>
              )}
            </NavLink>
          </div>

          {/* 2. My Quotes NavLink */}
          <div className="pt-3">
            <div className="sidebar-divider mx-3 mb-3" />
            <NavLink
              to="/quotes"
              className={({ isActive }) =>
                cn(
                  'nav-item group relative flex items-center justify-between',
                  isActive && 'nav-item-active',
                  collapsed && 'justify-center px-2'
                )
              }
            >
              <div className="flex items-center">
                <div className="relative">
                  <FileText className="h-5 w-5 shrink-0" />
                  {quotes.length > 0 && (
                    <span className="absolute -top-1 -right-1 flex h-2 w-2">
                      <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-primary opacity-75"></span>
                      <span className="relative inline-flex rounded-full h-2 w-2 bg-primary"></span>
                    </span>
                  )}
                </div>
                {!collapsed && (
                  <span
                    className={cn(
                      'transition-all duration-300 whitespace-nowrap ml-3'
                    )}
                  >
                    My Quotes
                  </span>
                )}
              </div>

              {!collapsed && quotes.length > 0 && (
                <span className="bg-primary text-primary-foreground font-mono text-[10px] font-bold px-1.5 py-0.5 rounded-full shrink-0 shadow-glow animate-fade-in mr-2">
                  {quotes.length}
                </span>
              )}

              {/* Tooltip for collapsed state */}
              {collapsed && (
                <div className="absolute left-full ml-2 px-2 py-1 bg-popover text-popover-foreground text-sm rounded-md opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none whitespace-nowrap z-50 shadow-lg border border-border">
                  My Quotes ({quotes.length})
                </div>
              )}
            </NavLink>
          </div>

          {/* 3. My Orders NavLink */}
          <div className="pt-2">
            <NavLink
              to="/orders"
              className={({ isActive }) =>
                cn(
                  'nav-item group relative flex items-center justify-between',
                  isActive && 'nav-item-active',
                  collapsed && 'justify-center px-2'
                )
              }
            >
              <div className="flex items-center">
                <Package className="h-5 w-5 shrink-0" />
                {!collapsed && (
                  <span className="transition-all duration-300 whitespace-nowrap ml-3">
                    My Orders
                  </span>
                )}
              </div>

              {/* Tooltip for collapsed state */}
              {collapsed && (
                <div className="absolute left-full ml-2 px-2 py-1 bg-popover text-popover-foreground text-sm rounded-md opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none whitespace-nowrap z-50 shadow-lg border border-border">
                  My Orders
                </div>
              )}
            </NavLink>
          </div>
        </nav>

        {/* Footer */}
        <div className={cn("border-t border-sidebar-border transition-all duration-300", collapsed ? "p-2 flex flex-col items-center justify-center" : "p-4")}>
          {collapsed ? (
            <div className="flex flex-col items-center gap-3 py-1">
              {isAuthenticated && user ? (
                <button
                  onClick={handleLogout}
                  className="h-9 w-9 rounded-full bg-primary/20 flex items-center justify-center text-primary hover:bg-destructive/20 hover:text-destructive transition-colors"
                  title={`Logout (${user.name})`}
                >
                  <User className="h-4 w-4" />
                </button>
              ) : (
                <button
                  onClick={() => navigate('/login')}
                  className="h-9 w-9 rounded-lg bg-primary text-primary-foreground flex items-center justify-center transition-colors hover:bg-primary/90 active:scale-95 border border-primary"
                  title="Log in / Sign up"
                >
                  <LogIn className="h-4 w-4" />
                </button>
              )}
            </div>
          ) : (
            <div className="space-y-4">
              {/* Auth Section */}
              {isAuthenticated && user ? (
                <div className="flex items-center justify-between border-b border-border/50 pb-4">
                  <div className="flex items-center gap-2 overflow-hidden">
                    <div className="h-8 w-8 rounded-full bg-primary/20 flex items-center justify-center shrink-0">
                      <User className="h-4 w-4 text-primary" />
                    </div>
                    <div className="flex flex-col overflow-hidden">
                      <span className="text-sm font-medium text-foreground truncate">
                        {user.name}
                      </span>
                      <span className="text-[10px] text-muted-foreground truncate">
                        {user.email}
                      </span>
                    </div>
                  </div>
                  <button
                    onClick={handleLogout}
                    className="p-1.5 text-muted-foreground hover:text-destructive hover:bg-destructive/10 rounded-md transition-colors shrink-0"
                    title="Logout"
                  >
                    <LogOut className="h-4 w-4" />
                  </button>
                </div>
              ) : (
                <div className="border-b border-border/50 pb-4">
                  <button
                    onClick={() => navigate('/login')}
                    className="w-full flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl font-semibold text-sm transition-colors border border-primary bg-primary text-primary-foreground hover:bg-primary/90 active:scale-95"
                  >
                    <LogIn className="h-4 w-4" />
                    <span>Log in / Sign up</span>
                  </button>
                </div>
              )}

              <div className="flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
                <div className="h-2 w-2 rounded-full bg-success animate-pulse" />
                <span>Online</span>
              </div>
              <p className="font-mono text-[11px] font-semibold text-slate-600 dark:text-slate-400 mt-1">
                © 2025 Fracktal Works
              </p>
            </div>
          )}
        </div>
    </>
  );

  return (
    <div className="flex h-screen bg-transparent">
      {/* Desktop Sidebar */}
      <aside
        className={cn(
          'hidden md:flex relative flex-col border-r border-sidebar-border bg-sidebar transition-all duration-300 ease-in-out overflow-visible',
          collapsed ? 'w-[72px]' : 'w-64'
        )}
      >
        {renderSidebarContent()}
      </aside>

      {/* Mobile Sidebar */}
      <Sheet open={isMobileMenuOpen} onOpenChange={setIsMobileMenuOpen}>
        <SheetContent side="left" className="p-0 w-[280px] flex flex-col bg-sidebar border-r border-sidebar-border">
          {renderSidebarContent()}
        </SheetContent>
      </Sheet>

      {/* Main Content */}
      <main className="flex-1 flex flex-col overflow-hidden bg-transparent w-full max-w-full">
        <TopNavbar onMenuClick={() => setIsMobileMenuOpen(true)} />
        <div className="flex-1 px-6 py-4 overflow-y-auto overflow-x-hidden">
          <div key={location.pathname} className="animate-page-enter">
            <Outlet />
          </div>
        </div>
      </main>

      <AlertDialog open={projectToDelete !== null} onOpenChange={(open) => { if (!open) setProjectToDelete(null); }}>
        <AlertDialogContent className="bg-card border-border text-foreground shadow-elevated rounded-2xl">
          <AlertDialogHeader>
            <AlertDialogTitle className="text-foreground">Are you sure you want to delete this project?</AlertDialogTitle>
            <AlertDialogDescription className="text-muted-foreground">
              This action cannot be undone. This will permanently delete the project and all associated files.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel className="border-border hover:bg-secondary text-foreground bg-transparent rounded-xl">Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={async () => {
                if (projectToDelete) {
                  await deleteFromBackend(projectToDelete);
                  removeProject(projectToDelete);
                  setProjectToDelete(null);
                }
              }}
              className="bg-destructive hover:bg-destructive/90 text-destructive-foreground rounded-xl shadow-sm"
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={partToDelete !== null} onOpenChange={(open) => { if (!open) setPartToDelete(null); }}>
        <AlertDialogContent className="bg-card border-border text-foreground shadow-elevated rounded-2xl">
          <AlertDialogHeader>
            <AlertDialogTitle className="text-foreground">Are you sure you want to remove this part?</AlertDialogTitle>
            <AlertDialogDescription className="text-muted-foreground">
              This will remove the part <strong className="text-foreground font-semibold">"{partToDelete?.itemName}"</strong> from the project.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel className="border-border hover:bg-secondary text-foreground bg-transparent rounded-xl">Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={async () => {
                if (partToDelete) {
                  await executeDeleteItem(partToDelete.projectId, partToDelete.itemId);
                  setPartToDelete(null);
                }
              }}
              className="bg-destructive hover:bg-destructive/90 text-destructive-foreground rounded-xl shadow-sm"
            >
              Remove
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
