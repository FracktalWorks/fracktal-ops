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
          <div className="h-7 flex items-center justify-center shrink-0">
            {/* Light Mode: Angled polygon clipPath */}
            <div
              className="h-7 w-8 flex items-center justify-start shrink-0 block dark:hidden"
              style={{ clipPath: "polygon(0% 0%, 81% 0%, 100% 100%, 0% 100%)" }}
            >
              <img
                src="/fracktal-logo.png"
                alt="Fracktal Works Icon"
                className="h-7 max-w-none object-left transition-all duration-300"
              />
            </div>
            {/* Dark Mode: Angled polygon clipPath */}
            <div
              className="h-7 w-8 flex items-center justify-start shrink-0 hidden dark:flex"
              style={{ clipPath: "polygon(0% 0%, 81% 0%, 100% 100%, 0% 100%)" }}
            >
              <img
                src="/fracktal-logo-dark.png"
                alt="Fracktal Works Icon"
                className="h-7 max-w-none object-left transition-all duration-300"
              />
            </div>
          </div>
        </div>
      ) : (
        <div className="flex flex-col justify-center gap-2 transition-all duration-300">
          {/* Expanded Mode: Full official Fracktal Works logotype PNGs for light/dark */}
          <div className="flex items-center justify-start">
            <img
              src="/fracktal-logo.png"
              alt="Fracktal Works"
              className="h-10 w-auto object-contain block dark:hidden transition-all duration-300"
            />
            <img
              src="/fracktal-logo-dark.png"
              alt="Fracktal Works"
              className="h-10 w-auto object-contain hidden dark:block transition-all duration-300"
            />
          </div>

        </div>
      )}
    </div>
  );
}
