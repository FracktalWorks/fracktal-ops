import {
  LayoutDashboard,
  FolderKanban,
  Plus,
  ClipboardList,
  Package,
  Database,
  Gauge,
  Printer,
  Code2,
  Settings,
  type LucideIcon,
} from 'lucide-react';

export interface NavItem {
  icon: LucideIcon;
  label: string;
  path: string;
  allowedRoles: string[];
  /** Exact-match required for NavLink (e.g. the index route) */
  end?: boolean;
}

export interface NavSection {
  label: string;
  items: NavItem[];
}

/**
 * Single source of truth for the merged dashboard's sidebar — replaces the
 * two hardcoded internalNavItems/adminNavItems arrays that used to live
 * inline in InternalLayout.tsx/AdminLayout.tsx. Internal items keep the
 * existing "admin can already reach internal" precedent (allowedRoles
 * includes both); admin-only config pages stay admin-exclusive.
 */
export const navSections: NavSection[] = [
  {
    label: 'Sales & BD',
    items: [
      { icon: LayoutDashboard, label: 'Dashboard', path: '/dashboard', allowedRoles: ['internal', 'admin'], end: true },
      { icon: FolderKanban, label: 'Projects', path: '/dashboard/projects', allowedRoles: ['internal', 'admin'] },
      { icon: Plus, label: 'New Quote', path: '/dashboard/quote/new', allowedRoles: ['internal', 'admin'] },
      { icon: ClipboardList, label: 'All Quotes', path: '/dashboard/quotes', allowedRoles: ['internal', 'admin'] },
      { icon: Package, label: 'Orders', path: '/dashboard/orders', allowedRoles: ['internal', 'admin'] },
    ],
  },
  {
    label: 'Configuration',
    items: [
      { icon: Database, label: 'Materials', path: '/dashboard/materials', allowedRoles: ['admin'] },
      { icon: Gauge, label: 'Infill & Precision', path: '/dashboard/infill', allowedRoles: ['admin'] },
      { icon: Printer, label: 'Machines', path: '/dashboard/machines', allowedRoles: ['admin'] },
      { icon: Code2, label: 'Pricing Engine', path: '/dashboard/engine', allowedRoles: ['admin'] },
      { icon: Settings, label: 'Overrides', path: '/dashboard/machine-materials', allowedRoles: ['admin'] },
      { icon: Settings, label: 'Settings', path: '/dashboard/settings', allowedRoles: ['admin'] },
    ],
  },
];

/** Route → breadcrumb/title label, extending TopNavbar's routeLabels map. */
export const dashboardRouteLabels: Record<string, string> = {
  '/dashboard': 'Dashboard',
  '/dashboard/projects': 'Projects',
  '/dashboard/quote/new': 'New Quote',
  '/dashboard/quotes': 'All Quotes',
  '/dashboard/orders': 'Orders',
  '/dashboard/materials': 'Materials',
  '/dashboard/infill': 'Infill & Precision',
  '/dashboard/machines': 'Machines',
  '/dashboard/engine': 'Pricing Engine',
  '/dashboard/machine-materials': 'Machine-Material Overrides',
  '/dashboard/settings': 'Settings',
};
