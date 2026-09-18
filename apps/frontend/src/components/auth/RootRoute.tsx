import { Navigate } from 'react-router-dom';
import { useStaffAuthStore } from '@/store/authStore';
import CustomerHomePage from '@/pages/customer/CustomerHomePage';

/**
 * Guards "/" specifically — found 2026-09-12 during the API surface audit:
 * unlike every other staff-vs-customer boundary in this app (ProtectedRoute
 * on /dashboard/*, the staff-only reference-data query hooks), the root
 * route had zero role awareness at all. A logged-in internal/admin user
 * landing on "/" by any means other than the one in-app breadcrumb link
 * (issue #166's fix only patched that one link, not the route itself) —
 * a bookmark, a typed URL, browser back — saw the full customer
 * upload/quoting portal instead of being sent to /dashboard.
 *
 * Deliberately narrow: only redirects an authenticated staff session away
 * from the customer home page. A staff member wanting to genuinely view
 * the customer portal (e.g. to reproduce a reported bug) has no explicit
 * "view as customer" escape hatch yet — that's a separate product decision,
 * not addressed here.
 */
export function RootRoute() {
  const { isAuthenticated, user } = useStaffAuthStore();

  if (isAuthenticated && (user?.role === 'internal' || user?.role === 'admin')) {
    return <Navigate to="/dashboard" replace />;
  }

  return <CustomerHomePage />;
}
