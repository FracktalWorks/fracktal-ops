import { useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { cn } from '@/lib/utils';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useProjectStore } from '@/store/projectStore';
import { useAuthStore } from '@/store/authStore';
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
  FileText,
  User,
  LogOut,
  LogIn,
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

const customerNavItems = [
  { icon: Upload,        label: 'Get Quote',  path: '/' },
  { icon: FolderKanban, label: 'Projects',   path: '/projects' },
  { icon: FileText,     label: 'My Quotes',  path: '/quotes' },
  { icon: Package,      label: 'My Orders',  path: '/orders' },
];


export function CustomerLayout() {
  const [collapsed, setCollapsed] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const { cart } = useCustomerJobStore();
  const { projects, removeProject, deleteFromBackend } = useProjectStore();
  const [projectsExpanded, setProjectsExpanded] = useState(true);
  const [projectToDelete, setProjectToDelete] = useState<string | null>(null);

  const { isAuthenticated, user, logout } = useAuthStore();

  return (
    <div className="flex h-screen bg-background">
      {/* Sidebar */}
      <aside
        className={cn(
          'flex flex-col border-r border-sidebar-border bg-sidebar transition-all duration-300 ease-in-out',
          collapsed ? 'w-[72px]' : 'w-64'
        )}
      >
        {/* Logo */}
        <div className="flex h-16 items-center justify-between border-b border-sidebar-border px-4">
          <div className={cn('flex items-center gap-3 overflow-hidden', collapsed && 'justify-center')}>
            <div className="flex h-9 w-9 items-center justify-center rounded-lg gradient-primary shadow-glow shrink-0">
              <Hexagon className="h-5 w-5 text-primary-foreground" />
            </div>
            <div
              className={cn(
                'transition-all duration-300 overflow-hidden whitespace-nowrap',
                collapsed ? 'w-0 opacity-0' : 'w-auto opacity-100'
              )}
            >
              <p className="font-bold text-foreground">Fracktal</p>
              <p className="text-xs text-muted-foreground font-mono">Customer Portal</p>
            </div>
          </div>
          <button
            onClick={() => setCollapsed(!collapsed)}
            className={cn(
              'flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-sidebar-accent hover:text-sidebar-accent-foreground transition-all duration-200 shrink-0',
              collapsed && 'absolute right-2'
            )}
          >
            {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          </button>
        </div>

        {/* Navigation */}
        <nav className="flex-1 space-y-1 p-3 overflow-y-auto">
          {/* Primary nav */}
          {customerNavItems.map((item) => (
            <NavLink
              key={item.path}
              to={item.path}
              end={item.path === '/'}
              className={({ isActive }) =>
                cn(
                  'nav-item group relative',
                  isActive && 'nav-item-active',
                  collapsed && 'justify-center px-2'
                )
              }
            >
              <div className="relative">
                <item.icon className="h-5 w-5 shrink-0" />
              </div>
              <span
                className={cn(
                  'transition-all duration-300 whitespace-nowrap',
                  collapsed ? 'w-0 opacity-0 ml-0' : 'w-auto opacity-100 ml-3'
                )}
              >
                {item.label}
              </span>

              {/* Tooltip for collapsed state */}
              {collapsed && (
                <div className="absolute left-full ml-2 px-2 py-1 bg-popover text-popover-foreground text-sm rounded-md opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none whitespace-nowrap z-50 shadow-lg border border-border">
                  {item.label}
                </div>
              )}
            </NavLink>
          ))}

          {/* ── Projects Section ─────────────────────────────── */}
          {projects.length > 0 && (
            <div className="mt-3">
              {/* Section header */}
              {!collapsed ? (
                <button
                  onClick={() => setProjectsExpanded((v) => !v)}
                  className="w-full flex items-center justify-between px-3 py-1.5 text-[10px] font-semibold text-muted-foreground uppercase tracking-widest hover:text-foreground transition-colors rounded-md hover:bg-sidebar-accent/40"
                >
                  <span>Projects</span>
                  {projectsExpanded ? (
                    <ChevronUp className="h-3 w-3" />
                  ) : (
                    <ChevronDown className="h-3 w-3" />
                  )}
                </button>
              ) : (
                <div className="px-3 py-1.5 flex justify-center">
                  <FolderOpen className="h-4 w-4 text-muted-foreground" />
                </div>
              )}

              {/* Project list */}
              {(projectsExpanded || collapsed) && (
                <div className="mt-1 space-y-0.5">
                  {projects.map((project) => (
                    <div
                      key={project.id}
                      onClick={() => navigate('/projects')}
                      className={cn(
                        'group flex items-center gap-2 rounded-lg px-3 py-2 text-xs text-muted-foreground hover:bg-sidebar-accent hover:text-sidebar-accent-foreground transition-all cursor-pointer',
                        collapsed && 'justify-center px-2'
                      )}
                      title={collapsed ? project.name : undefined}
                    >
                      {/* Folder icon — amber for needs_help, blue for in_review, violet for quoted, green for ordered */}
                      {project.status === 'ordered' ? (
                        <FolderOpen className="h-4 w-4 text-emerald-400 shrink-0" />
                      ) : project.status === 'quoted' ? (
                        <FolderOpen className="h-4 w-4 text-violet-400 shrink-0" />
                      ) : project.status === 'in_review' ? (
                        <Folder className="h-4 w-4 text-blue-400 shrink-0" />
                      ) : (
                        <Folder className="h-4 w-4 text-amber-400 shrink-0" />
                      )}

                      {!collapsed && (
                        <>
                          <div className="flex-1 min-w-0">
                            <p className="font-medium text-foreground truncate leading-tight">
                              {project.name}
                            </p>
                            <p className="text-[10px] text-muted-foreground/70 truncate">
                              {project.name} · {project.items[0]?.fileName ?? ''} {project.items[0]?.materialName ? `· ${project.items[0].materialName}` : ''}
                            </p>
                          </div>

                          {/* Remove button */}
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              setProjectToDelete(project.id);
                            }}
                            className="shrink-0 opacity-0 group-hover:opacity-100 transition-opacity p-0.5 rounded hover:bg-destructive/20 hover:text-destructive"
                            title="Remove project"
                          >
                            <X className="h-3 w-3" />
                          </button>
                        </>
                      )}

                      {/* Tooltip when sidebar collapsed */}
                      {collapsed && (
                        <div className="absolute left-full ml-2 px-2 py-1 bg-popover text-popover-foreground text-sm rounded-md opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none whitespace-nowrap z-50 shadow-lg border border-border">
                          {project.name}: {project.items[0]?.fileName ?? ''}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </nav>

        {/* Footer */}
        <div className="border-t border-sidebar-border p-4">
          <div
            className={cn(
              'transition-all duration-300 overflow-hidden space-y-4',
              collapsed ? 'opacity-0 h-0' : 'opacity-100'
            )}
          >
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
                  onClick={() => logout()}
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
                  className="w-full flex items-center justify-center gap-2 bg-primary/10 hover:bg-primary/20 text-primary py-2 rounded-lg text-sm font-medium transition-colors"
                >
                  <LogIn className="h-4 w-4" />
                  Log in / Sign up
                </button>
              </div>
            )}

            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <div className="h-2 w-2 rounded-full bg-success animate-pulse" />
              <span>Online</span>
            </div>
            <p className="font-mono text-[10px] text-muted-foreground/50 mt-1">
              © 2025 Fracktal Works
            </p>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 overflow-auto">
        <div className="p-6">
          <Outlet />
        </div>
      </main>

      <AlertDialog open={projectToDelete !== null} onOpenChange={(open) => { if (!open) setProjectToDelete(null); }}>
        <AlertDialogContent className="bg-[#111] border-[#222] text-white">
          <AlertDialogHeader>
            <AlertDialogTitle className="text-white">Are you sure you want to delete this project?</AlertDialogTitle>
            <AlertDialogDescription className="text-gray-400">
              This action cannot be undone. This will permanently delete the project and all associated files.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel className="border-[#333] hover:bg-[#222] text-white bg-transparent">Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={async () => {
                if (projectToDelete) {
                  await deleteFromBackend(projectToDelete);
                  removeProject(projectToDelete);
                  setProjectToDelete(null);
                }
              }}
              className="bg-destructive hover:bg-destructive/90 text-white"
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
