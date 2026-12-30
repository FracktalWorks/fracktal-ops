import { describe, it, expect, vi, beforeEach } from 'vitest';
import axios from 'axios';
import { analyzeDfm } from '../dfmCheckerApi';

vi.mock('axios', () => {
  const post = vi.fn();
  return { default: { post, create: vi.fn(() => ({ post })) } };
});

// The dfm service is being made private (#456): only the backend's service
// account may call it, so the browser must never call it directly.
describe('analyzeDfm', () => {
  beforeEach(() => vi.mocked(axios.post).mockReset().mockResolvedValue({ data: { score: 90 } }));

  it('goes through the backend, asking for the raw report', async () => {
    const file = new File(['solid x'], 'part.stl');
    await analyzeDfm({ file, materialKey: 'pla', autoOrient: true, processFamily: 'fdm' });

    expect(axios.post).toHaveBeenCalledTimes(1);
    const [url, form] = vi.mocked(axios.post).mock.calls[0] as [string, FormData];
    expect(url).toMatch(/\/api\/dfm\/analyze$/);
    expect(form.get('raw')).toBe('true');
    expect(form.get('materialKey')).toBe('pla');
    expect(form.get('materialId')).toBeNull();
  });

  it('sends the material id when it has one', async () => {
    await analyzeDfm({ file: new File(['solid x'], 'part.stl'), materialKey: 'pla', materialId: 'mat-1' });
    const [, form] = vi.mocked(axios.post).mock.calls[0] as [string, FormData];
    expect(form.get('materialId')).toBe('mat-1');
  });

  it('never creates a client for the dfm service itself', async () => {
    await analyzeDfm({ file: new File(['x'], 'a.stl') });
    expect(axios.create).not.toHaveBeenCalled();
  });
});
