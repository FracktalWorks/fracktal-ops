import { ThemeProvider } from "next-themes";
import { Toaster } from "@/components/ui/toaster";
import { Toaster as Sonner } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { QueryClientProvider } from "@tanstack/react-query";
import { createBrowserRouter, RouterProvider, Outlet, Navigate, useParams } from "react-router-dom";
import { lazy, Suspense, useEffect } from "react";
import { useCustomerAuthStore } from "@/store/authStore";
import { useProjectStore } from "@/store/projectStore";
import { queryClient } from "@/lib/queryClient";
import { useAllReferenceData } from "@/hooks/useReferenceData";
import { SplashScreen } from "@/components/ui/splash-screen";
import { ErrorBoundary, DefaultFallback } from "@/components/shared/ErrorBoundary";
import { RouteLoadingFallback } from "@/components/shared/RouteLoadingFallback";
import { useRouteError } from "react-router-dom";

function RouterErrorBoundary() {
  const error = useRouteError() as Error;
  return <DefaultFallback error={error} />;
}

// Layouts
import { CustomerLayout } from "@/components/layout/CustomerLayout";

// Auth
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { RootRoute } from "@/components/auth/RootRoute";

// Customer pages (public flow — kept eager; these are the pages the
// bundle-size fix below is protecting the first-load size of)
import CheckoutPage from "@/pages/customer/CheckoutPage";
import OrderPage from "@/pages/customer/OrderPage";
import OrdersListPage from "@/pages/customer/OrdersListPage";
import CustomerQuotesPage from "@/pages/customer/CustomerQuotesPage";
import QuoteDetailPage from "@/pages/customer/QuoteDetailPage";
import ProjectsPage from "@/pages/customer/ProjectsPage";
import { ResumeSessionPage } from "@/pages/customer/ResumeSessionPage";

// Merged Internal+Admin dashboard — every page below this line (plus its
// layout) is staff-only, reachable only after /dashboard's ProtectedRoute
// gate. Previously all statically imported here, which meant the entire
// dashboard (and everything it pulls in) shipped in the same single JS
// chunk as the public /dfm-check tool and the customer/staff login pages.
// React.lazy() + the <Suspense> around <RouterProvider> below splits each
// into its own chunk, fetched only on first navigation into /dashboard/*.
const DashboardLayout = lazy(() =>
  import("@/components/layout/DashboardLayout").then((m) => ({ default: m.DashboardLayout }))
);

// Internal pages
const InternalDashboard = lazy(() => import("@/pages/internal/InternalDashboard"));
const InternalQuoteBuilder = lazy(() => import("@/pages/internal/InternalQuoteBuilder"));
const InternalQuoteDetail = lazy(() => import("@/pages/internal/InternalQuoteDetail"));
const InternalQuotesList = lazy(() => import("@/pages/internal/InternalQuotesList"));
const InternalOrdersList = lazy(() => import("@/pages/internal/InternalOrdersList"));
const InternalOrderDetail = lazy(() => import("@/pages/internal/InternalOrderDetail"));

// Internal+Admin shared config pages (renamed from Admin* 2026-09-12 — all
// five are require_role(["internal","admin"]), never admin-exclusive; see
// CLAUDE.md's "Admin/Internal API consolidation" entry)
const InternalMaterials = lazy(() => import("@/pages/internal/InternalMaterials"));
const InternalMachines = lazy(() => import("@/pages/internal/InternalMachines"));
const InternalInfill = lazy(() => import("@/pages/internal/InternalInfill"));
const InternalEngine = lazy(() => import("@/pages/internal/InternalEngine"));
const InternalMachineMaterials = lazy(() => import("@/pages/internal/InternalMachineMaterials"));
const InternalChangeHistory = lazy(() => import("@/pages/internal/InternalChangeHistory"));
// Genuinely admin-only page — require_role(["admin"]) only, kept under
// pages/admin/ since that name is accurate here, unlike the five above.
const AdminSettings = lazy(() => import("@/pages/admin/AdminSettings"));
const AddStaffPage = lazy(() => import("@/pages/admin/AddStaffPage"));

// Standalone public tools (no auth, no portal layout)
import DfmCheckPage from "@/pages/DfmCheckPage";

// Auth pages
import NotFound from "@/pages/NotFound";
import LoginPage from "@/pages/auth/LoginPage";
import RegisterPage from "@/pages/auth/RegisterPage";
import StaffLoginPage from "@/pages/auth/StaffLoginPage";
import ForgotPasswordPage from "@/pages/auth/ForgotPasswordPage";
import ResetPasswordPage from "@/pages/auth/ResetPasswordPage";
import ChangePasswordPage from "@/pages/auth/ChangePasswordPage";

/** Redirects an old /internal or /admin :id route to its /dashboard equivalent, carrying the param. */
function ParamRedirect({ to }: { to: string }) {
  const params = useParams();
  const target = to.replace(/:(\w+)/g, (_, key) => params[key] ?? '');
  return <Navigate to={target} replace />;
}

// Create router with future flags to suppress warnings
const router = createBrowserRouter(
  [
    // Customer Portal (open to all)
    {
      element: <CustomerLayout />,
      errorElement: <RouterErrorBoundary />,
      children: [
        { path: "/", element: <RootRoute /> },
        { path: "/checkout", element: <CheckoutPage /> },
        { path: "/orders", element: <OrdersListPage /> },
        { path: "/order/:id", element: <OrderPage /> },
        { path: "/quotes", element: <CustomerQuotesPage /> },
        { path: "/login", element: <LoginPage /> },
        { path: "/register", element: <RegisterPage /> },
        // Forgot / reset password: one pair of pages for customers and staff,
        // open to anyone signed out, like /login. The reset says which sign-in
        // page to go to next.
        { path: "/forgot-password", element: <ForgotPasswordPage /> },
        { path: "/reset-password", element: <ResetPasswordPage /> },
        { path: "/quote/:id", element: <QuoteDetailPage /> },
        { path: "/projects", element: <ProjectsPage /> },
        { path: "/resume", element: <ResumeSessionPage /> },
        { path: "/account/password", element: <ChangePasswordPage portal="customer" /> },
      ],
    },
    // Standalone public tools (no auth, no portal layout)
    { path: "/dfm-check", element: <DfmCheckPage />, errorElement: <RouterErrorBoundary /> },
    // Staff login (no layout, standalone — not part of the merged shell).
    // One login page for both internal and admin; the server returns the role.
    { path: "/staff/login", element: <StaffLoginPage />, errorElement: <RouterErrorBoundary /> },
    // Adding a teammate is an admin screen inside the dashboard now
    // (/dashboard/staff/new, #497), not a standalone sign-up-style page. The
    // old URLs redirect there; its ProtectedRoute sends everyone else away.
    { path: "/staff/register", element: <Navigate to="/dashboard/staff/new" replace /> },
    // Old separate internal/admin auth URLs — kept as redirects, not
    // duplicate pages, for anyone with one bookmarked.
    { path: "/internal/login", element: <Navigate to="/staff/login" replace /> },
    { path: "/admin/login", element: <Navigate to="/staff/login" replace /> },
    { path: "/internal/register", element: <Navigate to="/dashboard/staff/new" replace /> },
    { path: "/admin/register", element: <Navigate to="/dashboard/staff/new" replace /> },
    // The customer Support Requests page was removed (it duplicated My
    // Projects' Needs Help / In Review / Quoted states); anyone with the
    // old URL bookmarked lands on My Projects instead of a 404.
    { path: "/support", element: <Navigate to="/projects" replace /> },
    // Merged Internal + Admin dashboard (protected: internal + admin;
    // admin-only children carry their own nested guard)
    {
      path: "/dashboard",
      errorElement: <RouterErrorBoundary />,
      element: (
        <ProtectedRoute allowedRoles={["internal", "admin"]}>
          <DashboardLayout />
        </ProtectedRoute>
      ),
      children: [
        { index: true, element: <InternalDashboard /> },
        { path: "quote/new", element: <InternalQuoteBuilder /> },
        { path: "quote/:id", element: <InternalQuoteDetail /> },
        { path: "quotes", element: <InternalQuotesList /> },
        { path: "orders", element: <InternalOrdersList /> },
        { path: "orders/:id", element: <InternalOrderDetail /> },
        { path: "account/password", element: <ChangePasswordPage portal="staff" /> },
        // The staff Projects page was removed (#379): staff work from Orders.
        { path: "projects", element: <Navigate to="/dashboard/orders" replace /> },
        { path: "projects/:id", element: <Navigate to="/dashboard/orders" replace /> },
        {
          // Opened to 'internal' 2026-08-12 — see navigation.ts's matching
          // comment. Settings (below) stays admin-only.
          path: "materials",
          element: (
            <ProtectedRoute allowedRoles={["internal", "admin"]}>
              <InternalMaterials />
            </ProtectedRoute>
          ),
        },
        // Processes are now managed inline on the Pricing Engine page
        // (Phase C, "Make Process the real top-level entity") — this path
        // stays only as a redirect for anyone with the old URL bookmarked.
        { path: "processes", element: <Navigate to="/dashboard/engine" replace /> },
        {
          path: "machines",
          element: (
            <ProtectedRoute allowedRoles={["internal", "admin"]}>
              <InternalMachines />
            </ProtectedRoute>
          ),
        },
        {
          path: "infill",
          element: (
            <ProtectedRoute allowedRoles={["internal", "admin"]}>
              <InternalInfill />
            </ProtectedRoute>
          ),
        },
        {
          path: "engine",
          element: (
            <ProtectedRoute allowedRoles={["internal", "admin"]}>
              <InternalEngine />
            </ProtectedRoute>
          ),
        },
        {
          path: "machine-materials",
          element: (
            <ProtectedRoute allowedRoles={["internal", "admin"]}>
              <InternalMachineMaterials />
            </ProtectedRoute>
          ),
        },
        {
          path: "change-history",
          element: (
            <ProtectedRoute allowedRoles={["internal", "admin"]}>
              <InternalChangeHistory />
            </ProtectedRoute>
          ),
        },
        {
          path: "settings",
          element: (
            <ProtectedRoute allowedRoles={["admin"]}>
              <AdminSettings />
            </ProtectedRoute>
          ),
        },
        {
          path: "staff/new",
          element: (
            <ProtectedRoute allowedRoles={["admin"]}>
              <AddStaffPage />
            </ProtectedRoute>
          ),
        },
      ],
    },
    // Old /internal/* and /admin/* URLs redirect into the merged /dashboard
    // (login/register above are the exception — they keep their own URLs)
    { path: "/internal", element: <Navigate to="/dashboard" replace /> },
    { path: "/internal/quote/new", element: <Navigate to="/dashboard/quote/new" replace /> },
    { path: "/internal/quote/:id", element: <ParamRedirect to="/dashboard/quote/:id" /> },
    { path: "/internal/quotes", element: <Navigate to="/dashboard/quotes" replace /> },
    { path: "/internal/orders", element: <Navigate to="/dashboard/orders" replace /> },
    { path: "/internal/orders/:id", element: <ParamRedirect to="/dashboard/orders/:id" /> },
    { path: "/internal/projects", element: <Navigate to="/dashboard/orders" replace /> },
    { path: "/internal/projects/:id", element: <Navigate to="/dashboard/orders" replace /> },
    { path: "/admin", element: <Navigate to="/dashboard" replace /> },
    { path: "/admin/materials", element: <Navigate to="/dashboard/materials" replace /> },
    { path: "/admin/processes", element: <Navigate to="/dashboard/engine" replace /> },
    { path: "/admin/printers", element: <Navigate to="/dashboard/machines" replace /> },
    { path: "/dashboard/printers", element: <Navigate to="/dashboard/machines" replace /> },
    { path: "/admin/infill", element: <Navigate to="/dashboard/infill" replace /> },
    { path: "/admin/engine", element: <Navigate to="/dashboard/engine" replace /> },
    { path: "/admin/settings", element: <Navigate to="/dashboard/settings" replace /> },
    // 404
    { path: "*", element: <NotFound /> },
  ],
);

/**
 * Pre-fetches materials/machines/processes/infill/precision into the React
 * Query cache on first mount, ahead of any route needing it — replaces the
 * old useAdminStore().fetchConfigurations() global fetch now that every
 * consumer reads this data via React Query instead. Rendered inside
 * QueryClientProvider (below), not in App itself, since useQuery needs a
 * QueryClientProvider ancestor.
 */
const ReferenceDataPrefetch = () => {
  useAllReferenceData();
  return null;
};

const App = () => {
  useEffect(() => {
    const handleBeforeUnload = (e: BeforeUnloadEvent) => {
      const isAuth = useCustomerAuthStore.getState().isAuthenticated;
      const hasActiveProject = !!useProjectStore.getState().activeSessionProjectId;
      
      if (!isAuth && hasActiveProject) {
        // Modern browsers ignore this string, but it triggers the generic prompt
        e.preventDefault();
        e.returnValue = "You have an unsaved session — save it before leaving?";
        return e.returnValue;
      }
    };
    window.addEventListener("beforeunload", handleBeforeUnload);
    return () => window.removeEventListener("beforeunload", handleBeforeUnload);
  }, []);

  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
      <SplashScreen />
      <QueryClientProvider client={queryClient}>
        <ReferenceDataPrefetch />
        <TooltipProvider>
          <Toaster />
          <Sonner />
          {/* Root-level crash net: a render exception anywhere below (any
              route, including the public /dfm-check tool) shows a recovery
              screen instead of taking the whole SPA to blank white. */}
          <ErrorBoundary>
            {/* Suspense boundary for the lazy-loaded /dashboard (Internal+
                Admin) routes above — only shown on the first navigation
                into one of them while its chunk downloads; every other
                route (customer flow, /dfm-check, login pages) is eager and
                never suspends. */}
            <Suspense fallback={<RouteLoadingFallback />}>
              <RouterProvider router={router} />
            </Suspense>
          </ErrorBoundary>
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
};

export default App;
