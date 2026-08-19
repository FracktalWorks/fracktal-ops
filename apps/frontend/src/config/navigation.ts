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
  /** Optional hover tooltip for a label that isn't self-explanatory from the
   * nav alone — e.g. "Projects" reads as generic project management, not
   * the needs_help lead queue it actually is. */
  description?: string;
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
      { icon: FolderKanban, label: 'Projects', path: '/dashboard/projects', allowedRoles: ['internal', 'admin'], description: 'Leads needing manual review before becoming an order — DFM failures, consult requests' },
      { icon: Plus, label: 'New Quote', path: '/dashboard/quote/new', allowedRoles: ['internal', 'admin'] },
      { icon: ClipboardList, label: 'All Quotes', path: '/dashboard/quotes', allowedRoles: ['internal', 'admin'] },
      { icon: Package, label: 'Orders', path: '/dashboard/orders', allowedRoles: ['internal', 'admin'] },
    ],
  },
  {
    label: 'Configuration',
    items: [
      // Opened to 'internal' 2026-08-12 at the founder's explicit request
      // (asked twice) — internal staff quoting/reviewing orders need to see
      // what material/machine/process config is actually driving a price,
      // not just admin. Settings stays admin-only: JWT/CORS/infra-level
      // knobs, not pricing config.
      { icon: Database, label: 'Materials', path: '/dashboard/materials', allowedRoles: ['internal', 'admin'] },
      { icon: Gauge, label: 'Infill & Precision', path: '/dashboard/infill', allowedRoles: ['internal', 'admin'] },
      { icon: Printer, label: 'Machines', path: '/dashboard/machines', allowedRoles: ['internal', 'admin'] },
      { icon: Code2, label: 'Pricing Engine', path: '/dashboard/engine', allowedRoles: ['internal', 'admin'] },
      { icon: Settings, label: 'Overrides', path: '/dashboard/machine-materials', allowedRoles: ['internal', 'admin'] },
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
