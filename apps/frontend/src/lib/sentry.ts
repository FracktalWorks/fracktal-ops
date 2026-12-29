// Sentry error tracking for the browser (#201). Off unless the build sets
// VITE_SENTRY_DSN (deploy.yml does, from the SENTRY_DSN_FRONTEND repository
// variable; a browser DSN is public by design). The SDK is loaded lazily so
// it never weighs on the first paint, and not at all without a DSN.
import type { Breadcrumb, ErrorEvent } from '@sentry/react';

const dsn = import.meta.env.VITE_SENTRY_DSN as string | undefined;

let sentry: Promise<typeof import('@sentry/react')> | null = null;

/** Blank the value of any `token` or `claim` query parameter (a
 * password-reset or resume link, a quote email's claim code), so a link's
 * code never reaches an error report. */
export function scrubTokens<T>(url: T): T {
  return (typeof url === 'string' ? url.replace(/([?&#](?:token|claim)=)[^&#\s]*/gi, '$1[redacted]') : url) as T;
}

/** Navigation breadcrumbs carry from/to URLs; fetch and xhr ones carry url. */
export function scrubBreadcrumb(breadcrumb: Breadcrumb): Breadcrumb {
  if (!breadcrumb.data) return breadcrumb;
  const data = { ...breadcrumb.data };
  for (const key of ['from', 'to', 'url']) {
    if (key in data) data[key] = scrubTokens(data[key]);
  }
  return { ...breadcrumb, data };
}

export function scrubEvent(event: ErrorEvent): ErrorEvent {
  if (event.request?.url) event.request = { ...event.request, url: scrubTokens(event.request.url) };
  return event;
}

export function initSentry(): void {
  if (!dsn || sentry) return;
  sentry = import('@sentry/react').then((Sentry) => {
    Sentry.init({
      dsn,
      environment: (import.meta.env.VITE_SENTRY_ENVIRONMENT as string | undefined) || import.meta.env.MODE,
      release: (import.meta.env.VITE_SENTRY_RELEASE as string | undefined) || undefined,
      // Errors only; no performance tracing or session replay.
      // No IP addresses or cookies are sent (the SDK's default).
      tracesSampleRate: 0,
      beforeBreadcrumb: scrubBreadcrumb,
      beforeSend: scrubEvent,
    });
    return Sentry;
  });
}

/** Report an error caught by an error boundary (uncaught errors and
 * unhandled rejections are captured by the SDK on its own). */
export function captureError(error: unknown, componentStack?: string | null): void {
  void sentry?.then((Sentry) =>
    Sentry.captureException(error, componentStack ? { contexts: { react: { componentStack } } } : undefined),
  );
}
