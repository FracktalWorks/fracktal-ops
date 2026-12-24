import { ThemeToggle } from "@/components/ui/theme-toggle";
import { ChevronRight, Home, Menu } from "lucide-react";
import { cn } from "@/lib/utils";
import { useLocation, Link } from "react-router-dom";
import { dashboardRouteLabels } from "@/config/navigation";
import { useCustomerAuthStore } from "@/store/authStore";
import { useProjectStore } from "@/store/projectStore";
import { SaveSessionModal } from "@/components/customer/SaveSessionModal";
import { NotificationBell } from "@/components/notifications/NotificationBell";
import { useState } from "react";

interface TopNavbarProps {
  className?: string;
  onMenuClick?: () => void;
}

const routeLabels: Record<string, string> = {
  "/": "Upload Parts",
  "/projects": "My Projects",
  "/quotes": "My Quotes",
  "/orders": "My Orders",
  "/checkout": "Checkout",
  "/login": "Login",
  "/register": "Register",
  "/resume": "Resume session",
  ...dashboardRouteLabels,
};

// Detail pages (<section>/<id>), customer and staff: the id in the URL is a
// raw UUID, so the crumb names the kind of record under its list instead
// (#628). The page's own heading shows the readable quote ID / order number.
const detailRoutes: Record<string, { label: string; parent: { label: string; path: string } }> = {
  "/dashboard/quote": { label: "Quote", parent: { label: "All Quotes", path: "/dashboard/quotes" } },
  "/dashboard/orders": { label: "Order", parent: { label: "Orders", path: "/dashboard/orders" } },
  "/order": { label: "Order", parent: { label: "My Orders", path: "/orders" } },
  "/quote": { label: "Quote", parent: { label: "My Quotes", path: "/quotes" } },
};

// A URL segment that is a record id, never something to show a person.
const looksLikeId = (segment: string) =>
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(segment) ||
  (segment.length >= 16 && /\d/.test(segment) && /^[0-9a-z_-]+$/i.test(segment) && (segment.match(/[0-9a-f]/gi)?.length ?? 0) / segment.length > 0.75);

export function getBreadcrumbs(pathname: string) {
  const isDashboard = pathname.startsWith("/dashboard");
  const rootPath = isDashboard ? "/dashboard" : "/";

  const crumbs: { label: string; path: string }[] = [
    { label: "Home", path: rootPath },
  ];

  if (pathname !== rootPath) {
    const segments = pathname.split("/").filter(Boolean);
    const parentPath = "/" + segments.slice(0, -1).join("/");
    const detail = !routeLabels[pathname] && segments.length > 1 ? detailRoutes[parentPath] : undefined;
    if (detail) {
      crumbs.push(detail.parent, { label: detail.label, path: pathname });
      return crumbs;
    }

    if (isDashboard && segments.length > 2) {
      const sectionPath = `/${segments[0]}/${segments[1]}`;
      if (sectionPath !== pathname && routeLabels[sectionPath]) {
        crumbs.push({ label: routeLabels[sectionPath], path: sectionPath });
      }
    }

    const last = segments[segments.length - 1] || "";
    const label = routeLabels[pathname] || (looksLikeId(last) ? "Details" : last);
    crumbs.push({ label, path: pathname });
  }

  return crumbs;
}

export function TopNavbar({ className, onMenuClick }: TopNavbarProps) {
  const location = useLocation();
  const crumbs = getBreadcrumbs(location.pathname);
  const pageTitle = routeLabels[location.pathname] || "Dashboard";

  const { isAuthenticated } = useCustomerAuthStore();
  const { activeSessionProjectId } = useProjectStore();
  const [isSaveSessionModalOpen, setIsSaveSessionModalOpen] = useState(false);

  return (
    <header
      className={cn(
        "sticky top-0 z-40 flex h-14 w-full items-center justify-between bg-card/60 dark:bg-card/40 backdrop-blur-xl border-b border-border/50 px-6 transition-all duration-300",
        className
      )}
    >
      {/* Left section: Breadcrumbs */}
      <div className="flex items-center gap-2">
        {onMenuClick && (
          <button
            onClick={onMenuClick}
            className="md:hidden mr-2 flex h-8 w-8 items-center justify-center rounded-lg border border-border/60 bg-secondary/50 hover:bg-secondary/80 hover:border-primary/30 text-muted-foreground hover:text-foreground transition-all duration-200"
            title="Open menu"
          >
            <Menu className="h-4 w-4" />
          </button>
        )}
        {/* Breadcrumb trail */}
        <nav className="flex items-center gap-1 text-xs">
          {crumbs.map((crumb, i) => {
            const isLast = i === crumbs.length - 1;
            return (
              <div key={crumb.path} className="flex items-center gap-1">
                {i > 0 && (
                  <ChevronRight className="h-3 w-3 text-muted-foreground/40" />
                )}
                {isLast ? (
                  <span className="font-semibold text-foreground tracking-tight">
                    {crumb.label}
                  </span>
                ) : (
                  <Link
                    to={crumb.path}
                    className="text-muted-foreground hover:text-foreground transition-colors font-medium flex items-center gap-1"
                  >
                    {i === 0 && <Home className="h-3 w-3" />}
                    {crumb.label}
                  </Link>
                )}
              </div>
            );
          })}
        </nav>
      </div>

      {/* Right section: Controls */}
      <div className="flex items-center gap-2">
        {!isAuthenticated && activeSessionProjectId && (
          <>
            <button
              onClick={() => setIsSaveSessionModalOpen(true)}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-primary/30 bg-primary/10 hover:bg-primary/20 text-primary transition-all duration-200 text-xs font-semibold whitespace-nowrap"
              title="Save Session"
            >
              Save Session
            </button>
            <div className="h-5 w-px bg-border/60 mx-1 hidden sm:block" />
          </>
        )}
        {/* Notification bell */}
        <NotificationBell />

        {/* Divider */}
        <div className="h-5 w-px bg-border/60" />

        {/* Theme Toggle */}
        <ThemeToggle />
      </div>

      {!isAuthenticated && activeSessionProjectId && (
        <SaveSessionModal
          open={isSaveSessionModalOpen}
          onOpenChange={setIsSaveSessionModalOpen}
          projectId={activeSessionProjectId}
        />
      )}
    </header>
  );
}
