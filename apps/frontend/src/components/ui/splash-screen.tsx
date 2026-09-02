import { useEffect, useState } from "react";
import { cn } from "@/lib/utils";

export function SplashScreen() {
  const [show, setShow] = useState(true);
  const [fade, setFade] = useState(false);

  useEffect(() => {
    // Wait for 1.2s before starting the fade out
    const fadeTimer = setTimeout(() => {
      setFade(true);
    }, 1200);

    // Remove from DOM after fade out completes (500ms transition)
    const removeTimer = setTimeout(() => {
      setShow(false);
    }, 1700);

    return () => {
      clearTimeout(fadeTimer);
      clearTimeout(removeTimer);
    };
  }, []);

  if (!show) return null;

  return (
    <div
      className={cn(
        "fixed inset-0 z-[100] flex flex-col items-center justify-center bg-background transition-opacity duration-500",
        fade ? "opacity-0 pointer-events-none" : "opacity-100"
      )}
    >
      <div className="flex flex-col items-center justify-center gap-6 animate-in slide-in-from-bottom-4 fade-in duration-700 ease-out">
        {/* Fracktal Logo — real light/dark image swap, same pattern
            BrandLogo.tsx already uses correctly. This previously faked dark
            mode with a CSS invert+hue-rotate filter, which distorts a
            multi-tone logo's actual colors instead of showing the real dark
            variant (reported live 2026-09-01: "Logo during startup is
            wrong" — a dark-mode viewer, almost certainly this). */}
        <div className="flex items-center justify-center">
          <img
            src="/fracktal-logo.png"
            alt="Fracktal Works"
            className="h-12 md:h-16 w-auto object-contain block dark:hidden"
          />
          <img
            src="/fracktal-logo-dark.png"
            alt="Fracktal Works"
            className="h-12 md:h-16 w-auto object-contain hidden dark:block"
          />
        </div>
        
        {/* Clean loading text */}
        <div className="text-sm font-medium text-muted-foreground animate-pulse">
          Loading...
        </div>
      </div>
    </div>
  );
}
