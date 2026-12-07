import { describe, it, expect, vi, afterEach } from 'vitest';

// #557: with VITE_API_URL unset (local dev), the engine API must still go to
// /api/internal/engine, where the backend mounts it, not /internal/engine.
// Each test re-imports the whole page module fresh, which takes over the
// default 5s when the full suite runs in parallel: allow 30s.
describe('InternalEngine API base', { timeout: 30_000 }, () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.resetModules();
  });

  it('defaults to /api when VITE_API_URL is unset', async () => {
    vi.stubEnv('VITE_API_URL', '');
    vi.resetModules();
    const { ENGINE_API_BASE } = await import('../InternalEngine');
    expect(ENGINE_API_BASE).toBe('/api/internal/engine');
  });

  it('uses VITE_API_URL when it is set', async () => {
    vi.stubEnv('VITE_API_URL', 'https://api.example.com/api');
    vi.resetModules();
    const { ENGINE_API_BASE } = await import('../InternalEngine');
    expect(ENGINE_API_BASE).toBe('https://api.example.com/api/internal/engine');
  });
});
