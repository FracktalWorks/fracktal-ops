import { ThemeToggle } from "@/components/ui/theme-toggle";
import { Activity } from "lucide-react";
import { cn } from "@/lib/utils";

interface TopNavbarProps {
  title?: string;
  subtitle?: string;
  className?: string;
}

export function TopNavbar({ className }: TopNavbarProps) {
  return (
    <header
      className={cn(
        "sticky top-0 z-40 flex h-16 w-full items-center justify-between bg-transparent px-6 transition-all duration-300",
        className
      )}
    >
      {/* Left section */}
      <div className="flex items-center gap-4" />

      {/* Right section: Theme Toggle & Controls */}
      <div className="flex items-center gap-3">
        <div className="flex items-center gap-2">
          <span className="text-xs font-mono text-muted-foreground hidden lg:inline-block mr-1">
            THEME:
          </span>
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}
