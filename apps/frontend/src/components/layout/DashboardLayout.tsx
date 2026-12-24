import { useState } from 'react';
import { NavLink, Outlet, useNavigate } from 'react-router-dom';
import { cn } from '@/lib/utils';
import { useStaffAuthStore } from '@/store/authStore';
import { usePermissions } from '@/hooks/usePermissions';
import { navSections } from '@/config/navigation';
import { BrandLogo } from '@/components/layout/BrandLogo';
import { TopNavbar } from '@/components/layout/TopNavbar';
import { Sheet, SheetContent } from '@/components/ui/sheet';
import { User, LogOut, KeyRound } from 'lucide-react';

/**
 * Unified shell for the merged Internal+Admin portal, replacing the two
 * ~95%-identical InternalLayout/AdminLayout files. Nav items are filtered by
 * role from one shared config instead of two hardcoded arrays, and the old
 * "Quick Links → Admin Panel" / "Back to Portal" cross-links are gone —
 * there's nothing left to link across once both role's items share one
 * sidebar. One consistent accent (brand red) everywhere, no more
 * amber-vs-red portal branding split.
 */
export function DashboardLayout() {
  const [collapsed, setCollapsed] = useState(false);
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const navigate = useNavigate();
  const { isAuthenticated, user, logout } = useStaffAuthStore();
  const { role, visibleNavSections } = usePermissions();

  const sections = visibleNavSections(navSections);

  const handleLogout = () => {
    logout();
    navigate('/staff/login');
  };

  const renderSidebarContent = () => (
    <>
      <div
        onClick={() => setCollapsed(!collapsed)}
        title={collapsed ? 'Click to expand sidebar' : 'Click to collapse sidebar'}
        className="relative flex h-24 items-center justify-center border-b border-sidebar-border px-3 cursor-pointer hover:bg-sidebar-accent/50 transition-colors duration-200 select-none group/logo"
      >
        <div className="flex-1 overflow-visible flex items-center justify-center">
          <BrandLogo collapsed={collapsed} portalTitle="Fracktal Ops" />
        </div>
      </div>

      <nav className="flex-1 space-y-1 p-3 overflow-y-auto overflow-x-hidden">
        {sections.map((section) => (
          <div key={section.label} className="mb-6 last:mb-0">
            <p
              className={cn(
                'px-3 mb-3 text-[10px] font-semibold text-muted-foreground uppercase tracking-widest transition-all duration-300',
                collapsed ? 'opacity-0 h-0 mb-0' : 'opacity-100'
              )}
            >
              {section.label}
            </p>

            {section.items.map((item) => (
              <NavLink
                key={item.path}
                to={item.path}
                end={item.end}
                title={item.description}
                className={({ isActive }) =>
                  cn('nav-item group relative', isActive && 'nav-item-active', collapsed && 'justify-center px-2')
                }
              >
                <item.icon className="h-5 w-5 shrink-0" />
                <span
                  className={cn(
                    'transition-all duration-300 whitespace-nowrap',
                    collapsed ? 'w-0 opacity-0 ml-0' : 'w-auto opacity-100 ml-3'
                  )}
                >
                  {item.label}
                </span>

                {collapsed && (
                  <div className="absolute left-full ml-2 px-2 py-1 bg-popover text-popover-foreground text-sm rounded-md opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none whitespace-nowrap z-50 border border-border">
                    {item.label}
                  </div>
                )}
              </NavLink>
            ))}
          </div>
        ))}
      </nav>

      <div
        className={cn(
          'border-t border-sidebar-border transition-all duration-300',
          collapsed ? 'p-2 flex flex-col items-center justify-center' : 'p-4'
        )}
      >
        {collapsed ? (
          <div className="flex flex-col items-center gap-3 py-1">
            {isAuthenticated && user && (
              <button
                onClick={handleLogout}
                className="h-9 w-9 rounded-full bg-primary/20 flex items-center justify-center text-primary hover:bg-destructive/20 hover:text-destructive transition-colors"
                title={`Sign out (${user.name})`}
              >
                <User className="h-4 w-4" />
              </button>
            )}
          </div>
        ) : (
          <div className="space-y-4">
            {isAuthenticated && user ? (
              <div className="flex items-center justify-between border-b border-border/50 pb-4">
                <div className="flex items-center gap-2 overflow-hidden">
                  <div className="h-8 w-8 rounded-full bg-primary/20 flex items-center justify-center shrink-0">
                    <User className="h-4 w-4 text-primary" />
                  </div>
                  <div className="flex flex-col overflow-hidden">
                    <span className="text-sm font-medium text-foreground truncate">{user.name}</span>
                    <span className="text-[10px] text-muted-foreground truncate">{user.email}</span>
                  </div>
                </div>
                <div className="flex items-center gap-1 shrink-0">
                  <button
                    onClick={() => navigate('/dashboard/account/password')}
                    className="p-1.5 text-muted-foreground hover:text-foreground hover:bg-muted rounded-md transition-colors"
                    title="Change password"
                    aria-label="Change password"
                  >
                    <KeyRound className="h-4 w-4" />
                  </button>
                  <button
                    onClick={handleLogout}
                    className="p-1.5 text-muted-foreground hover:text-destructive hover:bg-destructive/10 rounded-md transition-colors"
                    title="Sign out"
                  >
                    <LogOut className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ) : null}

            <div className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
              <div className="h-2 w-2 rounded-full bg-primary" />
              <span className="capitalize">{role || 'Staff'} Mode</span>
            </div>
            <p className="font-mono text-[11px] font-semibold text-muted-foreground mt-1">© {new Date().getFullYear()} Fracktal Works</p>
          </div>
        )}
      </div>
    </>
  );

  return (
    <div className="flex h-screen bg-transparent">
      <aside
        className={cn(
          'hidden md:flex flex-col border-r border-sidebar-border bg-sidebar transition-all duration-300 ease-in-out',
          collapsed ? 'w-[72px]' : 'w-64'
        )}
      >
        {renderSidebarContent()}
      </aside>

      <Sheet open={isMobileMenuOpen} onOpenChange={setIsMobileMenuOpen}>
        <SheetContent side="left" className="p-0 w-[280px] flex flex-col bg-sidebar border-r border-sidebar-border">
          {renderSidebarContent()}
        </SheetContent>
      </Sheet>

      <main className="flex-1 flex flex-col overflow-auto bg-transparent w-full max-w-full">
        <TopNavbar onMenuClick={() => setIsMobileMenuOpen(true)} />
        <div className="flex-1 p-6 overflow-auto">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
