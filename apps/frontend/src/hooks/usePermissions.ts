import { useStaffAuthStore } from '@/store/authStore';
import type { NavItem, NavSection } from '@/config/navigation';

/**
 * Thin role-check layer over authStore, kept intentionally binary
 * (admin/internal string roles only, no granular permission flags) —
 * drives nav visibility and any in-shell admin-only section gating.
 */
export function usePermissions() {
  const user = useStaffAuthStore((state) => state.user);
  const role = user?.role;
  const isAdmin = role === 'admin';
  const isInternal = role === 'internal' || isAdmin;

  const can = (allowedRoles: string[]) => !!role && allowedRoles.includes(role);

  const visibleNavItems = (items: NavItem[]): NavItem[] =>
    items.filter((item) => can(item.allowedRoles));

  const visibleNavSections = (sections: NavSection[]): NavSection[] =>
    sections
      .map((section) => ({ ...section, items: visibleNavItems(section.items) }))
      .filter((section) => section.items.length > 0);

  return { role, isAdmin, isInternal, can, visibleNavItems, visibleNavSections };
}
