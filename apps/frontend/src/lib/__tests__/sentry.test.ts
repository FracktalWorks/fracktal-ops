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

  it("blanks a quote email's claim code too (Metorite 1567)", async () => {
    const { scrubTokens, scrubBreadcrumb, scrubEvent } = await import('../sentry');
    expect(scrubTokens('https://q.example.com/quote/g1?claim=abc.def.ghi')).toBe(
      'https://q.example.com/quote/g1?claim=[redacted]',
    );
    expect(scrubTokens('/quote/g1?utm=email&CLAIM=abc&x=1')).toBe('/quote/g1?utm=email&CLAIM=[redacted]&x=1');
    // Only the parameter named claim: a word that ends in it is left alone.
    expect(scrubTokens('/orders?reclaim=1')).toBe('/orders?reclaim=1');
    const crumb = scrubBreadcrumb({ category: 'navigation', data: { from: '/quote/g1?claim=abc', to: '/quote/g1' } });
    expect(crumb.data).toEqual({ from: '/quote/g1?claim=[redacted]', to: '/quote/g1' });
    const event = scrubEvent({ type: undefined, request: { url: 'https://q.example.com/quote/g1#claim=xyz' } });
    expect(event.request?.url).toBe('https://q.example.com/quote/g1#claim=[redacted]');
  });
});
