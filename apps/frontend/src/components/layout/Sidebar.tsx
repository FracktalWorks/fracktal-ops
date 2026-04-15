import { useState } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import { cn } from '@/lib/utils';
import {
  LayoutDashboard,
  Upload,
  FileText,
  Settings,
  Database,
  Layers,
  Printer,
  ChevronLeft,
  ChevronRight,
  Hexagon,
  Code2,
  Gauge,
  ShoppingCart,
  Package,
  Users,
  Building2,
} from 'lucide-react';

// End-user flow
const customerItems = [
  { icon: LayoutDashboard, label: 'Dashboard', path: '/' },
  { icon: Upload, label: 'Upload Parts', path: '/upload' },
  { icon: Package, label: 'My Job', path: '/job' },
  { icon: ShoppingCart, label: 'Cart', path: '/checkout' },
  { icon: FileText, label: 'Quotes', path: '/quotes' },
];

// Internal team flow
const internalItems = [
  { icon: Building2, label: 'Internal Home', path: '/internal' },
  { icon: FileText, label: 'New Quote', path: '/internal/quote/new' },
];

// Admin items
const adminItems = [
  { icon: Database, label: 'Materials', path: '/admin/materials' },
  { icon: Layers, label: 'Processes', path: '/admin/processes' },
  { icon: Gauge, label: 'Infill & Precision', path: '/admin/configs' },
  { icon: Printer, label: 'Printers', path: '/admin/printers' },
  { icon: Code2, label: 'Pricing Engine', path: '/admin/pricing' },
  { icon: Settings, label: 'Settings', path: '/admin/settings' },
];

export function Sidebar() {
  const [collapsed, setCollapsed] = useState(false);
  const location = useLocation();

  return (
    <aside
      className={cn(
        'fixed left-0 top-0 z-40 flex h-screen flex-col border-r border-sidebar-border bg-sidebar transition-all duration-300 ease-out',
        collapsed ? 'w-[68px]' : 'w-64'
      )}
    >
      {/* Logo */}
      <div className="flex h-16 items-center justify-between border-b border-sidebar-border px-4">
        <div className="flex items-center gap-3 overflow-hidden">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl gradient-primary shadow-glow shrink-0">
            <Hexagon className="h-5 w-5 text-primary-foreground" />
          </div>
          <div className={cn(
            'transition-all duration-300 overflow-hidden whitespace-nowrap',
            collapsed ? 'w-0 opacity-0' : 'w-auto opacity-100'
          )}>
            <h1 className="font-semibold text-foreground">Fracktal</h1>
            <p className="text-xs text-muted-foreground font-mono">OPS v1.0</p>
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
        {/* Customer Flow */}
        <div className="space-y-1">
          {customerItems.map((item) => (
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
        </div>

        {/* Internal Team Section */}
        <div className="mt-6 pt-6 border-t border-sidebar-border">
          <p className={cn(
            'px-3 mb-3 text-[10px] font-semibold text-muted-foreground uppercase tracking-widest transition-all duration-300',
            collapsed ? 'opacity-0 h-0 mb-0' : 'opacity-100'
          )}>
            Internal
          </p>
          <div className="space-y-1">
            {internalItems.map((item) => (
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
          </div>
        </div>

        {/* Admin Section */}
        <div className="mt-6 pt-6 border-t border-sidebar-border">
          <p className={cn(
            'px-3 mb-3 text-[10px] font-semibold text-muted-foreground uppercase tracking-widest transition-all duration-300',
            collapsed ? 'opacity-0 h-0 mb-0' : 'opacity-100'
          )}>
            Admin
          </p>
          <div className="space-y-1">
            {adminItems.map((item) => (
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
          </div>
        </div>
      </nav>

      {/* Footer */}
      <div className="border-t border-sidebar-border p-4">
        <div className={cn(
          'transition-all duration-300 overflow-hidden',
          collapsed ? 'opacity-0 h-0' : 'opacity-100'
        )}>
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <div className="h-2 w-2 rounded-full bg-success animate-pulse" />
            <span>System Online</span>
          </div>
          <p className="font-mono text-[10px] text-muted-foreground/50 mt-1">
            Fracktal Works © 2025
          </p>
        </div>
      </div>
    </aside>
  );
}
