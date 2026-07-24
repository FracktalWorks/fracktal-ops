import { ThemeProvider } from "next-themes";
import { Toaster } from "@/components/ui/toaster";
import { Toaster as Sonner } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createBrowserRouter, RouterProvider, Outlet } from "react-router-dom";
import { useEffect } from "react";
import { useAdminStore } from "@/store/adminStore";
import { SplashScreen } from "@/components/ui/splash-screen";

// Layouts
import { CustomerLayout } from "@/components/layout/CustomerLayout";
import { InternalLayout } from "@/components/layout/InternalLayout";
import { AdminLayout } from "@/components/layout/AdminLayout";

// Auth
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";

// Customer pages
import CustomerHomePage from "@/pages/customer/CustomerHomePage";
import CheckoutPage from "@/pages/customer/CheckoutPage";
import OrderPage from "@/pages/customer/OrderPage";
import OrdersListPage from "@/pages/customer/OrdersListPage";
import CustomerQuotesPage from "@/pages/customer/CustomerQuotesPage";
import QuoteDetailPage from "@/pages/customer/QuoteDetailPage";
import ProjectsPage from "@/pages/customer/ProjectsPage";

// Internal pages
import InternalDashboard from "@/pages/internal/InternalDashboard";
import InternalQuoteBuilder from "@/pages/internal/InternalQuoteBuilder";
import InternalQuoteDetail from "@/pages/internal/InternalQuoteDetail";
import InternalQuotesList from "@/pages/internal/InternalQuotesList";
import InternalOrdersList from "@/pages/internal/InternalOrdersList";
import InternalOrderDetail from "@/pages/internal/InternalOrderDetail";
import InternalProjectsList from "@/pages/internal/InternalProjectsList";
import InternalProjectDetail from "@/pages/internal/InternalProjectDetail";

// Admin pages
import AdminDashboard from "@/pages/admin/AdminDashboard";
import AdminMaterials from "@/pages/admin/AdminMaterials";
import AdminProcesses from "@/pages/admin/AdminProcesses";
import AdminPrinters from "@/pages/admin/AdminPrinters";
import AdminInfill from "@/pages/admin/AdminInfill";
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

const queryClient = new QueryClient();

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
      children: [
        { index: true, element: <InternalDashboard /> },
        { path: "quote/new", element: <InternalQuoteBuilder /> },
        { path: "quote/:id", element: <InternalQuoteDetail /> },
        { path: "quotes", element: <InternalQuotesList /> },
        { path: "orders", element: <InternalOrdersList /> },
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
      children: [
        { index: true, element: <AdminDashboard /> },
        { path: "materials", element: <AdminMaterials /> },
        { path: "processes", element: <AdminProcesses /> },
        { path: "printers", element: <AdminPrinters /> },
        { path: "infill", element: <AdminInfill /> },
        { path: "engine", element: <AdminEngine /> },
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

export default App;
