import { useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { cn } from '@/lib/utils';
import { useAuthStore } from '@/store/authStore';
import {
  LayoutDashboard,
  Database,
  Layers,
  Printer,
  Gauge,
  Code2,
  Settings,
  ChevronLeft,
  ChevronRight,
  Hexagon,
  ArrowLeft,
  User,
  LogOut,
} from 'lucide-react';

const adminNavItems = [
  { icon: LayoutDashboard, label: 'Dashboard', path: '/admin' },
  { icon: Database, label: 'Materials', path: '/admin/materials' },
  { icon: Layers, label: 'Processes', path: '/admin/processes' },
  { icon: Gauge, label: 'Infill & Precision', path: '/admin/infill' },
  { icon: Printer, label: 'Printers', path: '/admin/printers' },
  { icon: Code2, label: 'Pricing Engine', path: '/admin/pricing' },
  { icon: Settings, label: 'Settings', path: '/admin/settings' },
];

export function AdminLayout() {
  const [collapsed, setCollapsed] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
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
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-destructive shadow-glow shrink-0">
              <Hexagon className="h-5 w-5 text-white" />
            </div>
            <div className={cn(
              'transition-all duration-300 overflow-hidden whitespace-nowrap',
              collapsed ? 'w-0 opacity-0' : 'w-auto opacity-100'
            )}>
              <p className="font-bold text-foreground">Fracktal</p>
              <p className="text-xs text-destructive font-mono">Admin Panel</p>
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

        {/* Back to portals */}
        <div className="p-3 border-b border-sidebar-border">
          <NavLink
            to="/"
            className={cn(
              'nav-item group relative text-muted-foreground hover:text-foreground',
              collapsed && 'justify-center px-2'
            )}
          >
            <ArrowLeft className="h-5 w-5 shrink-0" />
            <span className={cn(
              'transition-all duration-300 whitespace-nowrap',
              collapsed ? 'w-0 opacity-0 ml-0' : 'w-auto opacity-100 ml-3'
            )}>
              Back to Portal
            </span>
          </NavLink>
        </div>

        {/* Navigation */}
        <nav className="flex-1 space-y-1 p-3 overflow-y-auto">
          <p className={cn(
            'px-3 mb-3 text-[10px] font-semibold text-muted-foreground uppercase tracking-widest transition-all duration-300',
            collapsed ? 'opacity-0 h-0 mb-0' : 'opacity-100'
          )}>
            Configuration
          </p>
          
          {adminNavItems.map((item) => (
            <NavLink
              key={item.path}
              to={item.path}
              className={({ isActive }) =>
                cn(
                  'nav-item group relative',
                  isActive && 'nav-item-active',
                  collapsed && 'justify-center px-2'
                )
              }
            >
              <item.icon className="h-5 w-5 shrink-0" />
              <span className={cn(
                'transition-all duration-300 whitespace-nowrap',
                collapsed ? 'w-0 opacity-0 ml-0' : 'w-auto opacity-100 ml-3'
              )}>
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
        </nav>

        {/* Footer */}
        <div className="border-t border-sidebar-border p-4">
          <div className={cn(
            'transition-all duration-300 overflow-hidden space-y-4',
            collapsed ? 'opacity-0 h-0' : 'opacity-100'
          )}>
            {/* User info + logout */}
            {isAuthenticated && user ? (
              <div className="flex items-center justify-between border-b border-border/50 pb-4">
                <div className="flex items-center gap-2 overflow-hidden">
                  <div className="h-8 w-8 rounded-full bg-destructive/20 flex items-center justify-center shrink-0">
                    <User className="h-4 w-4 text-destructive" />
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
                  onClick={() => {
                    logout();
                    navigate('/admin/login');
                  }}
                  className="p-1.5 text-muted-foreground hover:text-destructive hover:bg-destructive/10 rounded-md transition-colors shrink-0"
                  title="Logout"
                >
                  <LogOut className="h-4 w-4" />
                </button>
              </div>
            ) : null}

            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <div className="h-2 w-2 rounded-full bg-destructive animate-pulse" />
              <span>Admin Mode</span>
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
    </div>
  );
}
