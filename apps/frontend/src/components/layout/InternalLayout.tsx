import { useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { cn } from '@/lib/utils';
import { useAuthStore } from '@/store/authStore';
import { BrandLogo } from '@/components/layout/BrandLogo';
import { TopNavbar } from '@/components/layout/TopNavbar';
import { Sheet, SheetContent } from '@/components/ui/sheet';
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
  FolderKanban,
  User,
  LogOut,
} from 'lucide-react';

const internalNavItems = [
  { icon: LayoutDashboard, label: 'Dashboard', path: '/internal' },
  { icon: FolderKanban, label: 'Projects', path: '/internal/projects' },
  { icon: Plus, label: 'New Quote', path: '/internal/quote/new' },
  { icon: ClipboardList, label: 'All Quotes', path: '/internal/quotes' },
  { icon: Package, label: 'Orders', path: '/internal/orders' },
];

export function InternalLayout() {
  const [collapsed, setCollapsed] = useState(false);
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const { isAuthenticated, user, logout } = useAuthStore();

  const renderSidebarContent = () => (
    <>
      {/* Clickable Logo to Toggle Collapse */}
        <div
          onClick={() => setCollapsed(!collapsed)}
          title={collapsed ? "Click to expand sidebar" : "Click to collapse sidebar"}
          className="relative flex h-24 items-center justify-center border-b border-sidebar-border px-3 cursor-pointer hover:bg-sidebar-accent/50 transition-colors duration-200 select-none group/logo"
        >
          <div className="flex-1 overflow-visible flex items-center justify-center">
            <BrandLogo collapsed={collapsed} portalTitle="Internal Portal" />
          </div>
        </div>

        {/* Navigation */}
        <nav className="flex-1 space-y-1 p-3 overflow-y-auto overflow-x-hidden">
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
              to="/admin"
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
        <div className={cn("border-t border-sidebar-border transition-all duration-300", collapsed ? "p-2 flex flex-col items-center justify-center" : "p-4")}>
          {collapsed ? (
            <div className="flex flex-col items-center gap-3 py-1">
              {isAuthenticated && user && (
                <button
                  onClick={() => {
                    logout();
                    navigate('/internal/login');
                  }}
                  className="h-9 w-9 rounded-full bg-amber-500/20 flex items-center justify-center text-amber-500 hover:bg-destructive/20 hover:text-destructive transition-colors"
                  title={`Logout (${user.name})`}
                >
                  <User className="h-4 w-4" />
                </button>
              )}
            </div>
          ) : (
            <div className="space-y-4">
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

              <div className="flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
                <div className="h-2 w-2 rounded-full bg-amber-500 animate-pulse" />
                <span>Internal Mode</span>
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
          'hidden md:flex flex-col border-r border-sidebar-border bg-sidebar transition-all duration-300 ease-in-out',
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
      <main className="flex-1 flex flex-col overflow-auto bg-transparent w-full max-w-full">
        <TopNavbar 
          title="RapidTool Internal Ops" 
          subtitle="Sales, BD & Order Processing Engine" 
          onMenuClick={() => setIsMobileMenuOpen(true)}
        />
        <div className="flex-1 p-6 overflow-auto">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
