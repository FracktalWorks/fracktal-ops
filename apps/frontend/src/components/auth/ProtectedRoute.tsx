import { Navigate, Outlet } from 'react-router-dom';
import { useAuthStore } from '@/store/authStore';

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
  const { isAuthenticated, user } = useAuthStore();

  // Not authenticated → redirect to appropriate login
  if (!isAuthenticated || !user) {
    // Determine which login page based on allowed roles
    if (allowedRoles.includes('admin')) {
      return <Navigate to="/admin/login" replace />;
    }
    if (allowedRoles.includes('internal')) {
      return <Navigate to="/internal/login" replace />;
    }
    return <Navigate to="/login" replace />;
  }

  // Authenticated but wrong role → redirect to their home portal
  if (!allowedRoles.includes(user.role || 'customer')) {
    const role = user.role || 'customer';
    if (role === 'admin') return <Navigate to="/admin" replace />;
    if (role === 'internal') return <Navigate to="/internal" replace />;
    return <Navigate to="/" replace />;
  }

  // Authorised → render children or outlet
  return children ? <>{children}</> : <Outlet />;
}
