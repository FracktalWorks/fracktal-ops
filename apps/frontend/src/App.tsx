<<<<<<< HEAD
import { ThemeProvider } from "next-themes";
=======
>>>>>>> 0e844a61 (first commit)
import { Toaster } from "@/components/ui/toaster";
import { Toaster as Sonner } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createBrowserRouter, RouterProvider, Outlet } from "react-router-dom";
<<<<<<< HEAD
import { useEffect } from "react";
import { useAdminStore } from "@/store/adminStore";
import { SplashScreen } from "@/components/ui/splash-screen";
=======
>>>>>>> 0e844a61 (first commit)

// Layouts
import { CustomerLayout } from "@/components/layout/CustomerLayout";
import { InternalLayout } from "@/components/layout/InternalLayout";
import { AdminLayout } from "@/components/layout/AdminLayout";

<<<<<<< HEAD
// Auth
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";

=======
>>>>>>> 0e844a61 (first commit)
// Customer pages
import CustomerHomePage from "@/pages/customer/CustomerHomePage";
import CheckoutPage from "@/pages/customer/CheckoutPage";
import OrderPage from "@/pages/customer/OrderPage";
import OrdersListPage from "@/pages/customer/OrdersListPage";
<<<<<<< HEAD
import CustomerQuotesPage from "@/pages/customer/CustomerQuotesPage";
import QuoteDetailPage from "@/pages/customer/QuoteDetailPage";
import ProjectsPage from "@/pages/customer/ProjectsPage";
=======
>>>>>>> 0e844a61 (first commit)

// Internal pages
import InternalDashboard from "@/pages/internal/InternalDashboard";
import InternalQuoteBuilder from "@/pages/internal/InternalQuoteBuilder";
import InternalQuoteDetail from "@/pages/internal/InternalQuoteDetail";
import InternalQuotesList from "@/pages/internal/InternalQuotesList";
import InternalOrdersList from "@/pages/internal/InternalOrdersList";
<<<<<<< HEAD
import InternalOrderDetail from "@/pages/internal/InternalOrderDetail";
import InternalProjectsList from "@/pages/internal/InternalProjectsList";
import InternalProjectDetail from "@/pages/internal/InternalProjectDetail";
=======
>>>>>>> 0e844a61 (first commit)

// Admin pages
import AdminDashboard from "@/pages/admin/AdminDashboard";
import AdminMaterials from "@/pages/admin/AdminMaterials";
import AdminProcesses from "@/pages/admin/AdminProcesses";
import AdminPrinters from "@/pages/admin/AdminPrinters";
import AdminInfill from "@/pages/admin/AdminInfill";
<<<<<<< HEAD
import AdminEngine from "@/pages/admin/AdminEngine";
import AdminSettings from "@/pages/admin/AdminSettings";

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
=======
import AdminPricing from "@/pages/admin/AdminPricing";
import AdminSettings from "@/pages/admin/AdminSettings";

// Other
import NotFound from "@/pages/NotFound";
>>>>>>> 0e844a61 (first commit)

const queryClient = new QueryClient();

// Create router with future flags to suppress warnings
const router = createBrowserRouter(
  [
<<<<<<< HEAD
    // Customer Portal (open to all)
=======
    // Customer Portal
>>>>>>> 0e844a61 (first commit)
    {
      element: <CustomerLayout />,
      children: [
        { path: "/", element: <CustomerHomePage /> },
        { path: "/checkout", element: <CheckoutPage /> },
        { path: "/orders", element: <OrdersListPage /> },
        { path: "/order/:id", element: <OrderPage /> },
<<<<<<< HEAD
        { path: "/quotes", element: <CustomerQuotesPage /> },
        { path: "/login", element: <LoginPage /> },
        { path: "/register", element: <RegisterPage /> },
        { path: "/quote/:id", element: <QuoteDetailPage /> },
        { path: "/projects", element: <ProjectsPage /> },
      ],
    },
    // Standalone public tools (no auth, no portal layout)
    { path: "/dfm-check", element: <DfmCheckPage /> },
    // Internal auth pages (no layout, standalone)
    { path: "/internal/login", element: <InternalLoginPage /> },
    { path: "/internal/register", element: <InternalRegister /> },
    // Internal Portal (protected: internal + admin)
    {
      path: "/internal",
      element: (
        <ProtectedRoute allowedRoles={["internal", "admin"]}>
          <InternalLayout />
        </ProtectedRoute>
      ),
=======
      ],
    },
    // Internal Portal
    {
      path: "/internal",
      element: <InternalLayout />,
>>>>>>> 0e844a61 (first commit)
      children: [
        { index: true, element: <InternalDashboard /> },
        { path: "quote/new", element: <InternalQuoteBuilder /> },
        { path: "quote/:id", element: <InternalQuoteDetail /> },
        { path: "quotes", element: <InternalQuotesList /> },
        { path: "orders", element: <InternalOrdersList /> },
<<<<<<< HEAD
        { path: "orders/:id", element: <InternalOrderDetail /> },
        { path: "projects", element: <InternalProjectsList /> },
        { path: "projects/:id", element: <InternalProjectDetail /> },
      ],
    },
    // Admin auth pages (no layout, standalone)
    { path: "/admin/login", element: <AdminLoginPage /> },
    { path: "/admin/register", element: <AdminRegisterPage /> },
    // Admin Portal (protected: admin only)
    {
      path: "/admin",
      element: (
        <ProtectedRoute allowedRoles={["admin"]}>
          <AdminLayout />
        </ProtectedRoute>
      ),
=======
      ],
    },
    // Admin Portal
    {
      path: "/admin",
      element: <AdminLayout />,
>>>>>>> 0e844a61 (first commit)
      children: [
        { index: true, element: <AdminDashboard /> },
        { path: "materials", element: <AdminMaterials /> },
        { path: "processes", element: <AdminProcesses /> },
        { path: "printers", element: <AdminPrinters /> },
        { path: "infill", element: <AdminInfill /> },
<<<<<<< HEAD
        { path: "engine", element: <AdminEngine /> },
=======
        { path: "pricing", element: <AdminPricing /> },
>>>>>>> 0e844a61 (first commit)
        { path: "settings", element: <AdminSettings /> },
      ],
    },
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

<<<<<<< HEAD
const App = () => {
  const fetchConfigs = useAdminStore((state) => state.fetchConfigurations);

  useEffect(() => {
    fetchConfigs();
  }, [fetchConfigs]);

  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
      <SplashScreen />
      <QueryClientProvider client={queryClient}>
        <TooltipProvider>
          <Toaster />
          <Sonner />
          <RouterProvider router={router} future={{ v7_startTransition: true }} />
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
};
=======
const App = () => (
  <QueryClientProvider client={queryClient}>
    <TooltipProvider>
      <Toaster />
      <Sonner />
      <RouterProvider router={router} />
    </TooltipProvider>
  </QueryClientProvider>
);
>>>>>>> 0e844a61 (first commit)

export default App;
