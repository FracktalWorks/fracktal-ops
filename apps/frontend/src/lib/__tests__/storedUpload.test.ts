import { describe, it, expect, vi } from 'vitest';
import { adoptStoredUrl, storedUrlOf } from '../storedUpload';

// #317: once Calculate has uploaded a part, nothing may upload it again.
const STORED = 'https://backend.example/api/files/quote/abc.stl';

describe('storedUrlOf', () => {
  it('prefers an already-stored URL over a local blob:', () => {
    expect(storedUrlOf(STORED, 'blob:http://x/1')).toBe(STORED);
    expect(storedUrlOf(undefined, STORED)).toBe(STORED);
  });

  it('finds nothing while only blob: URLs exist (an upload is needed)', () => {
    expect(storedUrlOf('blob:http://x/1', undefined, null, '')).toBeUndefined();
  });
});

describe('adoptStoredUrl', () => {
  it('switches a blob: part to the stored URL and says "do not upload"', () => {
    const part = { file: { id: 'f1', url: 'blob:http://x/1' }, config: { fileUrl: STORED } };
    const update = vi.fn();
    expect(adoptStoredUrl(part, update)).toBe(true);
    expect(update).toHaveBeenCalledWith('f1', { url: STORED });
    expect(part.file.url).toBe(STORED);
  });

  it('asks for an upload when nothing is stored yet', () => {
    const part = { file: { id: 'f1', url: 'blob:http://x/1' }, config: {} };
    const update = vi.fn();
    expect(adoptStoredUrl(part, update)).toBe(false);
    expect(update).not.toHaveBeenCalled();
  });

  it('leaves a part that already uses a stored URL alone', () => {
    const part = { file: { id: 'f1', url: STORED }, config: { fileUrl: STORED } };
    const update = vi.fn();
    expect(adoptStoredUrl(part, update)).toBe(false);
    expect(update).not.toHaveBeenCalled();
  });
});
