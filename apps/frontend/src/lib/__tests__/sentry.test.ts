import { describe, expect, it, vi } from 'vitest';

describe('sentry', () => {
  it('does nothing without a DSN (local dev, tests, previews)', async () => {
    vi.stubEnv('VITE_SENTRY_DSN', '');
    const { initSentry, captureError } = await import('../sentry');
    expect(() => initSentry()).not.toThrow();
    expect(() => captureError(new Error('boom'), 'at <Part>')).not.toThrow();
    vi.unstubAllEnvs();
  });
});

describe('sentry scrubbing', () => {
  it('blanks a link token in breadcrumbs and event URLs, and leaves the rest', async () => {
    const { scrubTokens, scrubBreadcrumb, scrubEvent } = await import('../sentry');
    expect(scrubTokens('https://q.example.com/reset-password?token=abc.def&x=1')).toBe(
      'https://q.example.com/reset-password?token=[redacted]&x=1',
    );
    expect(scrubTokens('/orders?status=open')).toBe('/orders?status=open');
    const crumb = scrubBreadcrumb({ category: 'navigation', data: { from: '/reset-password?token=abc', to: '/reset-password' } });
    expect(crumb.data).toEqual({ from: '/reset-password?token=[redacted]', to: '/reset-password' });
    const event = scrubEvent({ type: undefined, request: { url: 'https://q.example.com/resume?token=xyz' } });
    expect(event.request?.url).toBe('https://q.example.com/resume?token=[redacted]');
  });
});
