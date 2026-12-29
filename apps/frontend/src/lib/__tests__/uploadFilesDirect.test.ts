import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { apiClient, extractErrorMessage, resetUploadConfigCache, uploadFiles } from '../api';
import { DIRECT_UPLOAD_THRESHOLD_BYTES, FILE_TOO_LARGE_MESSAGE, FileTooLargeError } from '../uploadLimits';

// A File that reports a big size without holding the bytes.
function sizedFile(name: string, size: number): File {
  const f = new File([new Uint8Array(8)], name);
  Object.defineProperty(f, 'size', { value: size });
  return f;
}

const legacyAnswer = (names: string[]) => ({
  data: { message: 'Files uploaded successfully', files: names.map((n) => ({ original_name: n, url: `/api/files/quote/${n}` })) },
});

describe('uploadFiles routing', () => {
  let put: ReturnType<typeof vi.spyOn>;
  let get: ReturnType<typeof vi.spyOn>;
  let post: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    resetUploadConfigCache();
    put = vi.spyOn(apiClient, 'put').mockImplementation(async (_url: string, form: any) =>
      legacyAnswer((form as FormData).getAll('files').map((f: any) => f.name)) as any);
    get = vi.spyOn(apiClient, 'get');
    post = vi.spyOn(apiClient, 'post');
  });
  afterEach(() => vi.restoreAllMocks());

  it('small files: the old single request, and the config is never asked for', async () => {
    const res = await uploadFiles([sizedFile('a.stl', 1000)]);
    expect(put).toHaveBeenCalledTimes(1);
    expect(put.mock.calls[0][0]).toBe('/files/upload');
    expect(get).not.toHaveBeenCalled();
    expect(post).not.toHaveBeenCalled();
    expect(res.files[0].original_name).toBe('a.stl');
  });

  it('flag off: a file over 30 MB is refused before anything is sent (#696)', async () => {
    get.mockResolvedValue({ data: { directUploadEnabled: false } } as any);
    await expect(uploadFiles([sizedFile('big.stl', DIRECT_UPLOAD_THRESHOLD_BYTES + 1)])).rejects.toBeInstanceOf(FileTooLargeError);
    expect(get).toHaveBeenCalledWith('/upload/config');
    expect(put).not.toHaveBeenCalled();
    expect(post).not.toHaveBeenCalled();
  });

  it('config unreachable: treated as off, same refusal', async () => {
    get.mockRejectedValue(new Error('Network Error'));
    await expect(uploadFiles([sizedFile('big.stl', DIRECT_UPLOAD_THRESHOLD_BYTES + 1)])).rejects.toBeInstanceOf(FileTooLargeError);
    expect(put).not.toHaveBeenCalled();
    expect(post).not.toHaveBeenCalled();
  });

  it('flag off: small files are batched by #696's rules (30 MB per request)', async () => {
    await uploadFiles([sizedFile('a.stl', 20e6), sizedFile('b.stl', 20e6)]);
    expect(put).toHaveBeenCalledTimes(2);
  });

  it('flag on: a file over 300 MB is refused before anything is sent', async () => {
    get.mockResolvedValue({ data: { directUploadEnabled: true, maxDirectUploadBytes: 300e6, forwardMaxBytes: 30e6, chunkSizeBytes: 8 * 1024 * 1024 } } as any);
    await expect(uploadFiles([sizedFile('huge.stl', 300_000_001)])).rejects.toThrow(/larger than 300 MB/);
    expect(put).not.toHaveBeenCalled();
    expect(post).not.toHaveBeenCalled();
  });

  it('flag on: files over 30 MB skip assertUploadable; small ones still batch', async () => {
    get.mockResolvedValue({ data: { directUploadEnabled: true, maxDirectUploadBytes: 300e6, forwardMaxBytes: 30e6, chunkSizeBytes: 8 * 1024 * 1024 } } as any);
    post.mockImplementation(async (url: string) => url === '/upload/direct/start'
      ? { data: { uploadUrl: 'https://bucket/s', objectKey: 'quote/direct/k.stl', sessionToken: 't', chunkSizeBytes: 8 * 1024 * 1024 } } as any
      : { data: { message: 'ok', files: [{ original_name: 'big.stl' }] } } as any);
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{}', { status: 200 }));
    const big = sizedFile('big.stl', 200e6);
    big.slice = (() => new Blob([new Uint8Array(8)])) as any;
    const res = await uploadFiles([sizedFile('a.stl', 20e6), big, sizedFile('b.stl', 20e6)]);
    expect(put).toHaveBeenCalledTimes(2); // a and b: 40 MB, two requests
    expect(res.files.map((f) => f.original_name)).toEqual(['a.stl', 'big.stl', 'b.stl']);
  });

  it('flag on: the big file goes direct, the small one the old way, answers in order', async () => {
    get.mockResolvedValue({
      data: { directUploadEnabled: true, maxDirectUploadBytes: 300e6, forwardMaxBytes: 30e6, chunkSizeBytes: 8 * 1024 * 1024 },
    } as any);
    post.mockImplementation(async (url: string) => {
      if (url === '/upload/direct/start') {
        return { data: { uploadUrl: 'https://bucket/s', objectKey: 'quote/direct/k.stl', sessionToken: 't', chunkSizeBytes: 8 * 1024 * 1024 } } as any;
      }
      return { data: { message: 'ok', files: [{ original_name: 'big.stl', url: '/api/files/quote/big.stl', largeFile: true }] } } as any;
    });
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{}', { status: 200 }));
    const big = sizedFile('big.stl', DIRECT_UPLOAD_THRESHOLD_BYTES + 1);
    // slice() of the fake file: a Blob of the requested length is enough.
    big.slice = ((start = 0, end = big.size) => new Blob([new Uint8Array(Math.max(0, Math.min(end, 64) - start))])) as any;

    const progress: number[] = [];
    const res = await uploadFiles([big, sizedFile('small.stl', 1000)], undefined, { onProgress: (p) => progress.push(p.percent) });

    expect(put).toHaveBeenCalledTimes(1);
    expect((put.mock.calls[0][1] as FormData).getAll('files').map((f: any) => f.name)).toEqual(['small.stl']);
    expect(post.mock.calls.map((c) => c[0])).toEqual(['/upload/direct/start', '/upload/direct/complete']);
    expect(fetchSpy).toHaveBeenCalled();
    expect(res.files.map((f) => f.original_name)).toEqual(['big.stl', 'small.stl']);
    expect(res.files[0].largeFile).toBe(true);
    expect(progress[progress.length - 1]).toBe(100);
  });
});

describe('extractErrorMessage and 413s', () => {
  it('keeps a direct upload's own 413 message', () => {
    const err = { config: { url: '/upload/direct/start' }, response: { status: 413, data: { detail: 'File is larger than 300 MB.' } } };
    expect(extractErrorMessage(err)).toBe('File is larger than 300 MB.');
  });

  it('maps every other 413 to #696's message', () => {
    const err = { config: { url: '/files/upload' }, response: { status: 413, data: { detail: 'File is larger than 50MB.' } } };
    expect(extractErrorMessage(err)).toBe(FILE_TOO_LARGE_MESSAGE);
    expect(extractErrorMessage({ response: { status: 413 } })).toBe(FILE_TOO_LARGE_MESSAGE);
  });
});
