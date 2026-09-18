import { Navigate, Outlet } from 'react-router-dom';
import { useStaffAuthStore } from '@/store/authStore';

interface ProtectedRouteProps {
  allowedRoles: string[];
  children?: React.ReactNode;
}

/**
 * Route guard that checks authentication + role-based access.
 * Redirects unauthenticated users to the appropriate login page.
 * Redirects users without the correct role to their home portal.
 */
export function ProtectedRoute({ allowedRoles, children }: ProtectedRouteProps) {
  // Every call site in App.tsx guards a /dashboard, /internal, or /admin
  // route (allowedRoles is always ["internal","admin"] or ["admin"]) --
  // this component only ever guards the staff portal, never customer
  // routes, so it reads the staff-scoped session unconditionally.
  const { isAuthenticated, user } = useStaffAuthStore();

  // Not authenticated → redirect to login. Used to branch between
  // /internal/login and /admin/login depending on allowedRoles, which had
  // its own real bug (checking 'admin' first made /internal/login
  // unreachable via any redirect, found live 2026-08-10) purely because
  // there were two separate staff login pages to choose between. One
  // staff login page (2026-09-12) removes the branch entirely — every
  // staff-only route (allowedRoles containing 'internal' and/or 'admin')
  // sends an unauthenticated visitor to the same place.
  if (!isAuthenticated || !user) {
    if (allowedRoles.includes('internal') || allowedRoles.includes('admin')) {
      return <Navigate to="/staff/login" replace />;
    }
    return <Navigate to="/login" replace />;
  }

  // Authenticated but wrong role → redirect to their home portal
  if (!allowedRoles.includes(user.role || 'customer')) {
    const role = user.role || 'customer';
    if (role === 'admin' || role === 'internal') return <Navigate to="/dashboard" replace />;
    return <Navigate to="/" replace />;
  }

  // Authorised → render children or outlet
  return children ? <>{children}</> : <Outlet />;
}
