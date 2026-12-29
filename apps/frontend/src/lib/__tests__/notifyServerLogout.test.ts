// Metorite 1574: the sign-out notice is fire-and-forget and can never throw.
import { describe, it, expect, vi, afterEach } from 'vitest';
import { notifyServerLogout, LOGOUT_NOTICE_TIMEOUT_MS } from '@/lib/api';

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('notifyServerLogout', () => {
  it('posts to /auth/logout with the token, keepalive and a timeout', () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn(() => new Promise<Response>(() => {}));
    window.fetch = fetchMock as unknown as typeof fetch;

    notifyServerLogout('tok-1');

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toMatch(/\/auth\/logout$/);
    expect(init.method).toBe('POST');
    expect(init.keepalive).toBe(true);
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer tok-1');
    expect(init.signal?.aborted).toBe(false);
    vi.advanceTimersByTime(LOGOUT_NOTICE_TIMEOUT_MS);
    expect(init.signal?.aborted).toBe(true);
  });

  it('sends nothing without a token', () => {
    const fetchMock = vi.fn();
    window.fetch = fetchMock as unknown as typeof fetch;
    notifyServerLogout(null);
    notifyServerLogout('');
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('never throws, whether fetch rejects or throws', async () => {
    window.fetch = vi.fn(() => Promise.reject(new TypeError('offline'))) as unknown as typeof fetch;
    expect(() => notifyServerLogout('tok')).not.toThrow();
    window.fetch = vi.fn(() => { throw new Error('boom'); }) as unknown as typeof fetch;
    expect(() => notifyServerLogout('tok')).not.toThrow();
    await new Promise((r) => setTimeout(r, 0)); // no unhandled rejection
  });
});
