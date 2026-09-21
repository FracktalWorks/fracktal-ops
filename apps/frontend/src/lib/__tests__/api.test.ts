import { describe, it, expect } from 'vitest';
import { apiClient, DEFAULT_API_TIMEOUT_MS } from '../api';

describe('API Client Configuration (#195)', () => {
  it('configures a client-side timeout of 25s (25000ms)', () => {
    expect(DEFAULT_API_TIMEOUT_MS).toBe(25000);
    expect(apiClient.defaults.timeout).toBe(25000);
  });

  it('client-side timeout is well under the backend 300s ceiling', () => {
    const backendTimeoutMs = 300_000;
    expect(DEFAULT_API_TIMEOUT_MS).toBeLessThan(backendTimeoutMs);
    // Specifically within the recommended practical 15-25s window
    expect(DEFAULT_API_TIMEOUT_MS).toBeGreaterThanOrEqual(15000);
    expect(DEFAULT_API_TIMEOUT_MS).toBeLessThanOrEqual(25000);
  });
});
