import { ThemeProvider } from "next-themes";
import { Toaster } from "@/components/ui/toaster";
import { Toaster as Sonner } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { QueryClientProvider } from "@tanstack/react-query";
import { createBrowserRouter, RouterProvider, Outlet, Navigate, useParams } from "react-router-dom";
import { lazy, Suspense } from "react";
import { queryClient } from "@/lib/queryClient";
import { useAllReferenceData } from "@/hooks/useReferenceData";
import { SplashScreen } from "@/components/ui/splash-screen";
import { ErrorBoundary } from "@/components/shared/ErrorBoundary";
import { RouteLoadingFallback } from "@/components/shared/RouteLoadingFallback";

// Layouts
import { CustomerLayout } from "@/components/layout/CustomerLayout";

// Auth
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";

// Customer pages (public flow — kept eager; these are the pages the
// bundle-size fix below is protecting the first-load size of)
import CustomerHomePage from "@/pages/customer/CustomerHomePage";
import CheckoutPage from "@/pages/customer/CheckoutPage";
import OrderPage from "@/pages/customer/OrderPage";
import OrdersListPage from "@/pages/customer/OrdersListPage";
import CustomerQuotesPage from "@/pages/customer/CustomerQuotesPage";
import QuoteDetailPage from "@/pages/customer/QuoteDetailPage";
import ProjectsPage from "@/pages/customer/ProjectsPage";
import SupportPage from "@/pages/customer/SupportPage";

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
const InternalProjectsList = lazy(() => import("@/pages/internal/InternalProjectsList"));
const InternalProjectDetail = lazy(() => import("@/pages/internal/InternalProjectDetail"));

// Admin pages
const AdminMaterials = lazy(() => import("@/pages/admin/AdminMaterials"));
const AdminMachines = lazy(() => import("@/pages/admin/AdminMachines"));
const AdminInfill = lazy(() => import("@/pages/admin/AdminInfill"));
const AdminEngine = lazy(() => import("@/pages/admin/AdminEngine"));
const AdminMachineMaterials = lazy(() => import("@/pages/admin/AdminMachineMaterials"));
const AdminSettings = lazy(() => import("@/pages/admin/AdminSettings"));

// Standalone public tools (no auth, no portal layout)
import DfmCheckPage from "@/pages/DfmCheckPage";

// Auth pages
import NotFound from "@/pages/NotFound";
import LoginPage from "@/pages/auth/LoginPage";
import RegisterPage from "@/pages/auth/RegisterPage";
import InternalRegister from "@/pages/internal/InternalRegister";
import InternalLoginPage from "@/pages/internal/InternalLoginPage";
import AdminLoginPage from "@/pages/admin/AdminLoginPage";
import AdminRegisterPage from "@/pages/admin/AdminRegisterPage";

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
      children: [
        { path: "/", element: <CustomerHomePage /> },
        { path: "/checkout", element: <CheckoutPage /> },
        { path: "/orders", element: <OrdersListPage /> },
        { path: "/order/:id", element: <OrderPage /> },
        { path: "/quotes", element: <CustomerQuotesPage /> },
        { path: "/login", element: <LoginPage /> },
        { path: "/register", element: <RegisterPage /> },
        { path: "/quote/:id", element: <QuoteDetailPage /> },
        { path: "/projects", element: <ProjectsPage /> },
        { path: "/support", element: <SupportPage /> },
      ],
    },
    // Standalone public tools (no auth, no portal layout)
    { path: "/dfm-check", element: <DfmCheckPage /> },
    // Staff auth pages (no layout, standalone — not part of the merged shell)
    { path: "/internal/login", element: <InternalLoginPage /> },
    { path: "/internal/register", element: <InternalRegister /> },
    { path: "/admin/login", element: <AdminLoginPage /> },
    { path: "/admin/register", element: <AdminRegisterPage /> },
    // Merged Internal + Admin dashboard (protected: internal + admin;
    // admin-only children carry their own nested guard)
    {
      path: "/dashboard",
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
        { path: "projects", element: <InternalProjectsList /> },
        { path: "projects/:id", element: <InternalProjectDetail /> },
        {
          // Opened to 'internal' 2026-08-12 — see navigation.ts's matching
          // comment. Settings (below) stays admin-only.
          path: "materials",
          element: (
            <ProtectedRoute allowedRoles={["internal", "admin"]}>
              <AdminMaterials />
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
              <AdminMachines />
            </ProtectedRoute>
          ),
        },
        {
          path: "infill",
          element: (
            <ProtectedRoute allowedRoles={["internal", "admin"]}>
              <AdminInfill />
            </ProtectedRoute>
          ),
        },
        {
          path: "engine",
          element: (
            <ProtectedRoute allowedRoles={["internal", "admin"]}>
              <AdminEngine />
            </ProtectedRoute>
          ),
        },
        {
          path: "machine-materials",
          element: (
            <ProtectedRoute allowedRoles={["internal", "admin"]}>
              <AdminMachineMaterials />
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
    { path: "/internal/projects", element: <Navigate to="/dashboard/projects" replace /> },
    { path: "/internal/projects/:id", element: <ParamRedirect to="/dashboard/projects/:id" /> },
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
  {
    future: {
      // @ts-expect-error - v7 future flags for compatibility
      v7_startTransition: true,
      v7_relativeSplatPath: true,
    },
  }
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
              <RouterProvider router={router} future={{ v7_startTransition: true }} />
            </Suspense>
          </ErrorBoundary>
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
};

export default App;
