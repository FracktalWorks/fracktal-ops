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
