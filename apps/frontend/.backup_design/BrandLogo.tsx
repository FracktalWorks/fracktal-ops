import { cn } from "@/lib/utils";

interface BrandLogoProps {
  collapsed?: boolean;
  portalTitle?: string;
  className?: string;
}

export function BrandLogo({ collapsed = false, portalTitle = "Customer Portal", className }: BrandLogoProps) {
  return (
    <div
      className={cn(
        "group flex items-center transition-all duration-300 py-1 select-none",
        collapsed && "justify-center w-full",
        className
      )}
    >
      {collapsed ? (
        <div className="flex flex-col items-center justify-center gap-1.5" title="Fracktal Works">
          {/* Collapsed Mode: Angled polygon clipPath includes 100% of the red triangle while cutting around text */}
          <div
            className="h-7 w-8 flex items-center justify-start shrink-0"
            style={{ clipPath: "polygon(0% 0%, 81% 0%, 100% 100%, 0% 100%)" }}
          >
            <img
              src="/fracktal-logo.png"
              alt="Fracktal Works Icon"
              className="h-7 max-w-none object-left dark:invert dark:hue-rotate-180 transition-all duration-300"
            />
          </div>
          <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
        </div>
      ) : (
        <div className="flex flex-col justify-center gap-2 transition-all duration-300">
          {/* Expanded Mode: Full official Fracktal Works logotype PNG */}
          <div className="flex items-center justify-start">
            <img
              src="/fracktal-logo.png"
              alt="Fracktal Works"
              className="h-10 w-auto object-contain dark:invert dark:hue-rotate-180 transition-all duration-300"
            />
          </div>

          {/* Subtitle / Telemetry Badge */}
          <div className="flex items-center gap-2 mt-1">
            <span className="relative flex h-1.5 w-1.5 shrink-0">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
              <span className="relative inline-flex rounded-full h-1.5 w-1.5 bg-emerald-500 shadow-[0_0_6px_#10b981]" />
            </span>
            <span className="text-[10px] font-mono font-bold uppercase tracking-[0.28em] text-muted-foreground/85 transition-colors duration-300 group-hover:text-primary">
              {portalTitle}
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
