import { useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { cn } from '@/lib/utils';
import { useAuthStore } from '@/store/authStore';
import {
  LayoutDashboard,
  FileText,
  Plus,
  Package,
  ChevronLeft,
  ChevronRight,
  Hexagon,
  Users,
  ClipboardList,
  User,
  LogOut,
} from 'lucide-react';

const internalNavItems = [
  { icon: LayoutDashboard, label: 'Dashboard', path: '/internal' },
  { icon: Plus, label: 'New Quote', path: '/internal/quote/new' },
  { icon: ClipboardList, label: 'All Quotes', path: '/internal/quotes' },
  { icon: Package, label: 'Orders', path: '/internal/orders' },
];

export function InternalLayout() {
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
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-amber-500 shadow-glow shrink-0">
              <Hexagon className="h-5 w-5 text-white" />
            </div>
            <div className={cn(
              'transition-all duration-300 overflow-hidden whitespace-nowrap',
              collapsed ? 'w-0 opacity-0' : 'w-auto opacity-100'
            )}>
              <p className="font-bold text-foreground">Fracktal</p>
              <p className="text-xs text-amber-500 font-mono">Internal Portal</p>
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
          <p className={cn(
            'px-3 mb-3 text-[10px] font-semibold text-muted-foreground uppercase tracking-widest transition-all duration-300',
            collapsed ? 'opacity-0 h-0 mb-0' : 'opacity-100'
          )}>
            Sales & BD
          </p>
          
          {internalNavItems.map((item) => (
            <NavLink
              key={item.path}
              to={item.path}
              end={item.path === '/internal'}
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

          {/* Quick links to admin */}
          <div className="mt-6 pt-6 border-t border-sidebar-border">
            <p className={cn(
              'px-3 mb-3 text-[10px] font-semibold text-muted-foreground uppercase tracking-widest transition-all duration-300',
              collapsed ? 'opacity-0 h-0 mb-0' : 'opacity-100'
            )}>
              Quick Links
            </p>
            <NavLink
              to="/admin/pricing"
              className={cn(
                'nav-item group relative text-muted-foreground',
                collapsed && 'justify-center px-2'
              )}
            >
              <Users className="h-5 w-5 shrink-0" />
              <span className={cn(
                'transition-all duration-300 whitespace-nowrap',
                collapsed ? 'w-0 opacity-0 ml-0' : 'w-auto opacity-100 ml-3'
              )}>
                Admin Panel
              </span>
            </NavLink>
          </div>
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
                  <div className="h-8 w-8 rounded-full bg-amber-500/20 flex items-center justify-center shrink-0">
                    <User className="h-4 w-4 text-amber-500" />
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
                    navigate('/internal/login');
                  }}
                  className="p-1.5 text-muted-foreground hover:text-destructive hover:bg-destructive/10 rounded-md transition-colors shrink-0"
                  title="Logout"
                >
                  <LogOut className="h-4 w-4" />
                </button>
              </div>
            ) : null}

            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <div className="h-2 w-2 rounded-full bg-amber-500 animate-pulse" />
              <span>Internal Mode</span>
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
