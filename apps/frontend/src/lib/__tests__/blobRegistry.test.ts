import { describe, it, expect } from 'vitest';
import { getCleanModelUrl, fileCacheKey, withDownloadName } from '../blobRegistry';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';
const KEY = `quote/${'ab'.repeat(32)}.stl`;
const SIGNED = `https://old-host.example/api/files/${KEY}?exp=1800000000&sig=0123456789abcdef0123456789abcdef`;

describe('signed file links', () => {
  it('keeps the full key and signature, moving the link onto the current backend host', () => {
    // Dropping the quote/ prefix or the query made every preview 403 once links were signed.
    expect(getCleanModelUrl(SIGNED)).toBe(`${BACKEND}/api/files/${KEY}?exp=1800000000&sig=0123456789abcdef0123456789abcdef`);
    expect(getCleanModelUrl(`/api/files/${KEY}`)).toBe(`${BACKEND}/api/files/${KEY}`);
  });

  it('caches a model under its link without the signature', () => {
    expect(fileCacheKey(SIGNED)).toBe(`https://old-host.example/api/files/${KEY}`);
    expect(fileCacheKey(SIGNED.replace('1800000000', '1800003600'))).toBe(fileCacheKey(SIGNED));
    expect(fileCacheKey('blob:http://x/abc')).toBe('blob:http://x/abc');
  });

  it('asks for the download under the customer file name', () => {
    expect(withDownloadName(SIGNED, 'Bracket v2.stl')).toBe(`${SIGNED}&name=Bracket%20v2.stl`);
    expect(withDownloadName(`/api/files/${KEY}`, 'a.stl')).toBe(`/api/files/${KEY}?name=a.stl`);
    expect(withDownloadName('blob:http://x/abc', 'a.stl')).toBe('blob:http://x/abc');
    expect(withDownloadName(SIGNED, undefined)).toBe(SIGNED);
  });
});
