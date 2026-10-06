import { Component, type ErrorInfo, type ReactNode } from 'react';
import { AlertTriangle, RotateCcw } from 'lucide-react';
import { captureError } from '@/lib/sentry';

interface ErrorBoundaryProps {
  children: ReactNode;
  /**
   * Custom fallback UI. Either a fixed node, or a function that receives the
   * caught error plus a `reset()` callback (clears the boundary's error
   * state so `children` is given a fresh mount attempt without a full page
   * reload — useful for a narrow boundary around one widget rather than the
   * whole page). Defaults to `DefaultFallback` below.
   */
  fallback?: ReactNode | ((error: Error, reset: () => void) => ReactNode);
}

interface ErrorBoundaryState {
  error: Error | null;
}

/**
 * A render-exception safety net. React error boundaries currently require a
 * class component — function components can't implement
 * getDerivedStateFromError/componentDidCatch — so this stays a class even
 * though the rest of the app is hooks-based.
 *
 * Without this, a render crash anywhere (the 3D viewer rendering arbitrary
 * user-uploaded geometry is the realistic case) takes the entire SPA to a
 * blank white screen with no recovery path, including on the public,
 * unauthenticated /dfm-check tool.
 */
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    // Logged, not swallowed — matches this codebase's existing convention
    // (plain console.error, no dedicated logging service wired up yet; see
    // ModelViewer.tsx / adminStore.ts for the same pattern).
    console.error('ErrorBoundary caught a render error:', error, errorInfo.componentStack);
    captureError(error, errorInfo.componentStack);
  }

  reset = () => {
    this.setState({ error: null });
  };

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;

    if (typeof this.props.fallback === 'function') {
      return this.props.fallback(error, this.reset);
    }
    if (this.props.fallback) return this.props.fallback;

    return <DefaultFallback onRetry={this.reset} />;
  }
}

export function DefaultFallback({ onRetry, error }: { onRetry?: () => void, error?: Error }) {
  const isChunkError = error?.message?.match(/Failed to fetch dynamically imported module/i) || 
                       error?.message?.match(/Importing a module script failed/i);
                       
  const title = isChunkError ? "App updated" : "Something went wrong";
  const message = isChunkError 
    ? "A new version of the app is available. Please reload the page to continue." 
    : "This page hit an unexpected error. Try reloading — if it keeps happening, please let us know what you were doing when it broke.";

  return (
    <div className="flex min-h-screen items-center justify-center bg-muted px-4">
      <div className="card-industrial max-w-md w-full p-8 text-center space-y-4">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-destructive/10">
          <AlertTriangle className="h-6 w-6 text-destructive" />
        </div>
        <div>
          <h1 className="text-xl font-bold text-foreground">{title}</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            {message}
          </p>
        </div>
        <button
          onClick={() => window.location.reload()}
          className="btn-primary mx-auto"
        >
          <RotateCcw className="h-4 w-4" />
          Reload page
        </button>
      </div>
    </div>
  );
}
