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

  // Not authenticated → redirect to appropriate login.
  // Check 'internal' first: /internal/login's backend accepts BOTH
  // internal and admin roles (auth.py's internal_login), while
  // /admin/login only accepts admin. The merged dashboard's outer guard
  // allows both roles (["internal", "admin"]) — checking 'admin' first
  // meant every unauthenticated visit, regardless of whether it came from
  // /internal or /admin, landed on /admin/login, making /internal/login
  // unreachable via any redirect. Only routes that are genuinely
  // admin-exclusive (allowedRoles = ["admin"], no "internal") still land
  // on /admin/login. Found live 2026-08-10.
  if (!isAuthenticated || !user) {
    if (allowedRoles.includes('internal')) {
      return <Navigate to="/internal/login" replace />;
    }
    if (allowedRoles.includes('admin')) {
      return <Navigate to="/admin/login" replace />;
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
