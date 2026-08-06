import { describe, it, expect, vi } from 'vitest';
import { sendQuote, updateQuoteStatus } from '../lib/api';

// Since we want to test the API functions, we should mock the apiClient they use
import { apiClient } from '../lib/api-client';

vi.mock('../lib/api-client', () => ({
  apiClient: {
    post: vi.fn(),
    patch: vi.fn(),
  }
}));

describe('Quote Status API', () => {
  it('sendQuote should call POST /quotes/:id/send', async () => {
    (apiClient.post as any).mockResolvedValueOnce({ data: { status: 'sent', id: '123' } });
    
    const res = await sendQuote('123');
    
    expect(apiClient.post).toHaveBeenCalledWith('/quotes/123/send');
    expect(res.status).toBe('sent');
  });

  it('updateQuoteStatus should call PATCH /quotes/:id/status', async () => {
    (apiClient.patch as any).mockResolvedValueOnce({ data: { status: 'accepted', id: '123' } });
    
    const res = await updateQuoteStatus('123', 'accepted');
    
    expect(apiClient.patch).toHaveBeenCalledWith('/quotes/123/status', { status: 'accepted' });
    expect(res.status).toBe('accepted');
  });
});
