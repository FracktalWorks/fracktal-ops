import { useTheme } from "next-themes";
import { Sun, Moon, Monitor, ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";
import { useEffect, useState } from "react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

export function ThemeToggle({ className }: { className?: string }) {
  const { theme, setTheme } = useTheme();
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  if (!mounted) {
    return (
      <div className={cn("h-9 w-28 rounded-xl bg-secondary/80 animate-pulse border border-border/80", className)} />
    );
  }

  const activeTheme = theme || "system";
  
  const ActiveIcon = {
    light: Sun,
    dark: Moon,
    system: Monitor,
  }[activeTheme] || Monitor;

  const activeLabel = {
    light: "Light",
    dark: "Dark",
    system: "System",
  }[activeTheme] || "System";

  const themes = [
    { id: "light", label: "Light", icon: Sun },
    { id: "dark", label: "Dark", icon: Moon },
    { id: "system", label: "System", icon: Monitor },
  ];

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          className={cn(
            "group flex items-center gap-2 rounded-xl border border-border/85 bg-secondary/60 hover:bg-secondary/90 hover:border-primary/40 hover:text-foreground backdrop-blur-xl px-3.5 py-2 text-xs font-semibold text-muted-foreground shadow-sm transition-all duration-300 active:scale-95 select-none cursor-pointer",
            className
          )}
        >
          <ActiveIcon className="h-3.5 w-3.5 text-primary drop-shadow-[0_0_8px_hsl(var(--primary)/0.35)]" />
          <span className="font-mono uppercase tracking-wider">{activeLabel}</span>
          <ChevronDown className="h-3.5 w-3.5 text-muted-foreground/60 transition-transform duration-300 group-data-[state=open]:rotate-180" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="bg-card/95 backdrop-blur-2xl border-border/70 shadow-elevated p-1 rounded-xl min-w-[120px] z-50">
        {themes.map((t) => {
          const Icon = t.icon;
          const isActive = theme === t.id;

          return (
            <DropdownMenuItem
              key={t.id}
              onClick={() => setTheme(t.id)}
              className={cn(
                "flex items-center gap-2.5 px-3 py-2 text-xs font-semibold rounded-lg cursor-pointer transition-colors duration-200 focus:bg-primary/10 focus:text-primary",
                isActive ? "text-primary bg-primary/5 font-bold" : "text-muted-foreground hover:text-foreground"
              )}
            >
              <Icon className={cn("h-3.5 w-3.5", isActive && "text-primary")} />
              <span>{t.label}</span>
            </DropdownMenuItem>
          );
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
