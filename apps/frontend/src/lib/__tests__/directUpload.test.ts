import { describe, it, expect, vi } from 'vitest';
import {
  directUploadFile,
  isUploadCancelled,
  offsetFromRange,
  resumableUpload,
  type HttpClient,
} from '../directUpload';

// A fake resumable session (the GCS protocol, as the backend's local stand-in
// also speaks it). `fail` makes the n-th call (0-based) throw a network error
// before anything is stored.
function fakeSession(total: number, opts: { fail?: Set<number>; acceptOnly?: number; noRange?: boolean } = {}) {
  let stored = 0;
  const calls: { range: string; bytes: number }[] = [];
  const fetchImpl = vi.fn(async (_url: string, init: RequestInit) => {
    const range = (init.headers as Record<string, string>)['Content-Range'];
    const body = init.body as Blob | undefined;
    calls.push({ range, bytes: body ? body.size : 0 });
    if (init.signal?.aborted) throw new DOMException('aborted', 'AbortError');
    if (opts.fail?.has(calls.length - 1)) throw new TypeError('Failed to fetch');
    const m = range.match(/^bytes (\d+)-(\d+)\/(\d+)$/);
    if (m && Number(m[1]) === stored) {
      const accepted = opts.acceptOnly && calls.length === 1 ? opts.acceptOnly : body!.size;
      stored += accepted;
    }
    if (stored >= total) return new Response('{}', { status: 200 });
    const headers = new Headers();
    if (stored > 0 && !opts.noRange) headers.set('Range', `bytes=0-${stored - 1}`);
    return new Response(null, { status: 308, headers });
  });
  return { fetchImpl, calls, get stored() { return stored; } };
}

const blob = (n: number) => new Blob([new Uint8Array(n)]);
const noSleep = () => Promise.resolve();

describe('resumableUpload', () => {
  it('sends each chunk with the right Content-Range', async () => {
    const s = fakeSession(25);
    await resumableUpload(blob(25), 'https://bucket/session', { chunkSize: 10, fetchImpl: s.fetchImpl as any, sleep: noSleep });
    expect(s.calls.map((c) => c.range)).toEqual(['bytes 0-9/25', 'bytes 10-19/25', 'bytes 20-24/25']);
    expect(s.calls.map((c) => c.bytes)).toEqual([10, 10, 5]);
    expect(s.fetchImpl.mock.calls.every(([, init]) => (init as RequestInit).method === 'PUT')).toBe(true);
  });

  it('defaults to 8 MiB chunks', async () => {
    const total = 8 * 1024 * 1024 + 3;
    const s = fakeSession(total);
    await resumableUpload(blob(total), 'u', { fetchImpl: s.fetchImpl as any, sleep: noSleep });
    expect(s.calls.map((c) => c.range)).toEqual([`bytes 0-8388607/${total}`, `bytes 8388608-8388610/${total}`]);
  });

  it('resumes from the server\'s offset after a failed chunk', async () => {
    // Call 1 (the second chunk) fails; the client asks where the server got
    // to (bytes */25) and resends from there.
    const s = fakeSession(25, { fail: new Set([1]) });
    await resumableUpload(blob(25), 'u', { chunkSize: 10, fetchImpl: s.fetchImpl as any, sleep: noSleep });
    expect(s.calls.map((c) => c.range)).toEqual([
      'bytes 0-9/25',
      'bytes 10-19/25', // failed
      'bytes */25', // where are we?
      'bytes 10-19/25',
      'bytes 20-24/25',
    ]);
    expect(s.stored).toBe(25);
  });

  it('resends from a partial offset the server reports', async () => {
    // The server kept only 4 of the first 10 bytes: the next chunk starts at 4.
    const s = fakeSession(25, { acceptOnly: 4 });
    await resumableUpload(blob(25), 'u', { chunkSize: 10, fetchImpl: s.fetchImpl as any, sleep: noSleep });
    expect(s.calls.map((c) => c.range)).toEqual(['bytes 0-9/25', 'bytes 4-13/25', 'bytes 14-23/25', 'bytes 24-24/25']);
  });

  it('gives up after 3 retries of one chunk', async () => {
    const s = fakeSession(25, { fail: new Set([1, 2, 3, 4, 5, 6, 7, 8, 9]) });
    await expect(
      resumableUpload(blob(25), 'u', { chunkSize: 10, fetchImpl: s.fetchImpl as any, sleep: noSleep }),
    ).rejects.toThrow();
    const chunkTries = s.calls.filter((c) => c.range === 'bytes 10-19/25').length;
    expect(chunkTries).toBe(4); // the first try + 3 retries
  });

  it('a 308 without Range (bucket CORS not exposing it) is a failure, not a loop', async () => {
    const s = fakeSession(25, { noRange: true });
    await expect(
      resumableUpload(blob(25), 'u', { chunkSize: 10, fetchImpl: s.fetchImpl as any, sleep: noSleep }),
    ).rejects.toThrow();
    expect(s.calls.length).toBeLessThan(20);
  });

  it('reports progress after every chunk', async () => {
    const s = fakeSession(25);
    const percents: number[] = [];
    await resumableUpload(blob(25), 'u', {
      chunkSize: 10, fetchImpl: s.fetchImpl as any, sleep: noSleep,
      onProgress: (p) => percents.push(p.percent),
    });
    expect(percents).toEqual([0, 40, 80, 100]);
  });

  it('cancel stops it: no more PUTs, a cancelled error', async () => {
    const s = fakeSession(25);
    const controller = new AbortController();
    const done = resumableUpload(blob(25), 'u', {
      chunkSize: 10, fetchImpl: s.fetchImpl as any, sleep: noSleep, signal: controller.signal,
      onProgress: (p) => { if (p.loaded === 10) controller.abort(); },
    });
    const err = await done.catch((e) => e);
    expect(isUploadCancelled(err)).toBe(true);
    expect(s.calls.map((c) => c.range)).toEqual(['bytes 0-9/25']);
  });
});

describe('directUploadFile', () => {
  it('start -> chunks -> complete, returning complete\'s answer', async () => {
    const s = fakeSession(12);
    const post = vi.fn(async (url: string, _body?: unknown, _config?: unknown) => {
      if (url === '/upload/direct/start') {
        return { data: { uploadUrl: 'https://bucket/s1', objectKey: 'quote/direct/k.stl', sessionToken: 'tok', chunkSizeBytes: 5, expiresAt: '', provider: 'gcs' } };
      }
      return { data: { message: 'Files uploaded successfully', files: [{ url: '/api/files/quote/x.stl' }] } };
    });
    const http: HttpClient = { post: post as any };
    const file = new File([new Uint8Array(12)], 'big.stl');
    const res = await directUploadFile<any>(http, file, { fetchImpl: s.fetchImpl as any, sleep: noSleep });
    expect(post.mock.calls[0][0]).toBe('/upload/direct/start');
    expect(post.mock.calls[0][1]).toMatchObject({ fileName: 'big.stl', sizeBytes: 12 });
    expect(s.calls.map((c) => c.range)).toEqual(['bytes 0-4/12', 'bytes 5-9/12', 'bytes 10-11/12']);
    expect(post.mock.calls[1]).toEqual(['/upload/direct/complete', { objectKey: 'quote/direct/k.stl', sessionToken: 'tok' }, expect.anything()]);
    expect(res.files[0].url).toBe('/api/files/quote/x.stl');
  });
});

describe('offsetFromRange', () => {
  it('reads "bytes=0-n" as n + 1 bytes held', () => {
    expect(offsetFromRange('bytes=0-8388607')).toBe(8388608);
    expect(offsetFromRange(null)).toBe(0);
  });
});
