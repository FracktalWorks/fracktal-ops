import { describe, it, expect, vi, beforeEach } from 'vitest';

// api.ts's apiClient is a module-private `axios.create(...)` instance, not
// exported — there is no `lib/api-client` module in this codebase. Mock
// axios.create() itself so the instance api.ts builds internally is the
// mock we can assert against. vi.mock() factories are hoisted above
// imports, so the mock instance has to be created via vi.hoisted() too —
// a plain top-level const here throws "Cannot access before initialization".
const mockInstance = vi.hoisted(() => ({
  post: vi.fn(), patch: vi.fn(), get: vi.fn(),
  // api.ts also registers request/response interceptors on the instance
  // at module load time — the mock needs the same shape or that
  // registration throws before any test body even runs.
  interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
}));
vi.mock('axios', () => ({
  default: { create: vi.fn(() => mockInstance) },
}));

import { sendQuote, updateQuoteStatus } from '../lib/api';

describe('Quote Status API', () => {
  beforeEach(() => {
    mockInstance.post.mockReset();
    mockInstance.patch.mockReset();
  });

  it('sendQuote should call POST /quotes/:id/send', async () => {
    mockInstance.post.mockResolvedValueOnce({ data: { status: 'sent', id: '123' } });

    const res = await sendQuote('123');

    expect(mockInstance.post).toHaveBeenCalledWith('/quotes/123/send');
    expect(res.status).toBe('sent');
  });

  it('updateQuoteStatus should call PATCH /quotes/:id/status', async () => {
    mockInstance.patch.mockResolvedValueOnce({ data: { status: 'accepted', id: '123' } });

    const res = await updateQuoteStatus('123', 'accepted');

    expect(mockInstance.patch).toHaveBeenCalledWith('/quotes/123/status', { status: 'accepted' });
    expect(res.status).toBe('accepted');
  });
});
