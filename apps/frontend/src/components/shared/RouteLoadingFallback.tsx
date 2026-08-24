import { Loader2 } from "lucide-react";

/** Suspense fallback for lazy-loaded routes (see App.tsx). Only shown on the
 * first navigation into a code-split route while its chunk downloads —
 * already-fetched chunks resolve instantly on subsequent visits. */
export function RouteLoadingFallback() {
  return (
    <div className="flex h-screen w-full items-center justify-center bg-background">
      <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
    </div>
  );
}
