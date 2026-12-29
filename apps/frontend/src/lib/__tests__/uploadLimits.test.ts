import { describe, it, expect, vi, afterEach } from 'vitest';
// The backend's limit, read as text: the two must agree.
import backendLimits from '../../../../backend/app/api/core/upload_limits.py?raw';
import {
  MAX_UPLOAD_BYTES,
  MAX_UPLOAD_MB,
  MAX_FILES_PER_UPLOAD,
  FILE_TOO_LARGE_MESSAGE,
  FILES_TOO_LARGE_MESSAGE,
  FileTooLargeError,
  batchBySize,
  isTooLarge,
} from '../uploadLimits';
import { apiClient, uploadFiles, analyzeDFM } from '../api';
import { analyzeDfm } from '../dfmCheckerApi';

const sized = (name: string, size: number) => {
  const f = new File(['x'], name);
  Object.defineProperty(f, 'size', { value: size });
  return f;
};

describe('the upload limit (Metorite 1569)', () => {
  it('is 30 MB, decimal', () => {
    expect(MAX_UPLOAD_BYTES).toBe(30_000_000);
    expect(MAX_UPLOAD_MB).toBe(30);
  });

  it("is under Cloud Run's 32 MiB request-body limit", () => {
    expect(MAX_UPLOAD_BYTES).toBeLessThan(32 * 1024 * 1024);
  });

  it('matches the backend', () => {
    const m = backendLimits.match(/^MAX_UPLOAD_BYTES = ([\d_]+)\s*$/m);
    expect(m, 'MAX_UPLOAD_BYTES not found in upload_limits.py').not.toBeNull();
    expect(Number(m![1].replace(/_/g, ''))).toBe(MAX_UPLOAD_BYTES);
  });

  it('allows 50 files per request, the same as the backend', () => {
    expect(MAX_FILES_PER_UPLOAD).toBe(50);
    const m = backendLimits.match(/^MAX_FILES_PER_UPLOAD = ([\d_]+)\s*$/m);
    expect(m, 'MAX_FILES_PER_UPLOAD not found in upload_limits.py').not.toBeNull();
    expect(Number(m![1].replace(/_/g, ''))).toBe(MAX_FILES_PER_UPLOAD);
  });

  it('prints MB the way the backend does', () => {
    // The same table as test_upload_limits.py's test_mb_prints_like_a_js_number.
    for (const [bytes, text] of [[30_000_000, '30'], [30_500_000, '30.5'], [12_345_678, '12.345678'], [1_000_001, '1.000001']] as const) {
      expect(`${bytes / 1_000_000}`).toBe(text);
    }
  });

  it('has a singular and a plural message', () => {
    expect(FILE_TOO_LARGE_MESSAGE).toMatch(/^This file is larger than 30 MB, the current limit\./);
    expect(FILES_TOO_LARGE_MESSAGE).toBe(
      'These files are larger than 30 MB, the current limit. Larger uploads are coming soon. For now, reduce the file sizes or email us at 3dprint@fracktal.in.',
    );
  });

  it('allows exactly the limit and refuses one byte more', () => {
    expect(isTooLarge({ size: MAX_UPLOAD_BYTES })).toBe(false);
    expect(isTooLarge({ size: MAX_UPLOAD_BYTES + 1 })).toBe(true);
  });
});

describe('batchBySize', () => {
  it('keeps each group within the limit, in order', () => {
    const files = [10, 10, 10, 5, 30, 1].map((mb, i) => sized(`${i}.stl`, mb * 1_000_000));
    const batches = batchBySize(files);
    expect(batches.map((b) => b.map((f) => f.name))).toEqual([['0.stl', '1.stl', '2.stl'], ['3.stl'], ['4.stl'], ['5.stl']]);
    for (const b of batches) expect(b.reduce((n, f) => n + f.size, 0)).toBeLessThanOrEqual(MAX_UPLOAD_BYTES);
  });

  it('puts small files in one group', () => {
    expect(batchBySize([sized('a.stl', 1000), sized('b.stl', 2000)])).toHaveLength(1);
  });

  it('puts at most 50 files in a group, however small', () => {
    const files = Array.from({ length: 120 }, (_, i) => sized(`${i}.stl`, 1000));
    const batches = batchBySize(files);
    expect(batches.map((b) => b.length)).toEqual([50, 50, 20]);
    expect(batches.flat()).toEqual(files);
  });
});

describe('uploads over the limit are never sent', () => {
  afterEach(() => vi.restoreAllMocks());

  it('uploadFiles refuses a 31 MB file before any request', async () => {
    const put = vi.spyOn(apiClient, 'put');
    await expect(uploadFiles([sized('big.stl', 31_000_000)])).rejects.toThrow(FILE_TOO_LARGE_MESSAGE);
    await expect(uploadFiles([sized('big.stl', 31_000_000)])).rejects.toBeInstanceOf(FileTooLargeError);
    expect(put).not.toHaveBeenCalled();
  });

  it('uploadFiles splits files across requests so none passes the limit', async () => {
    const put = vi.spyOn(apiClient, 'put').mockImplementation(async (_url, body: any) => ({
      data: {
        message: 'ok',
        files: (body as FormData).getAll('files').map((f) => ({ original_name: (f as File).name })),
      },
    }));
    const files = ['a', 'b', 'c'].map((n) => sized(`${n}.stl`, 20_000_000));
    const res = await uploadFiles(files);
    expect(put).toHaveBeenCalledTimes(3);
    expect(res.files.map((f) => f.original_name)).toEqual(['a.stl', 'b.stl', 'c.stl']);
  });

  it('uploadFiles sends 120 small files as requests of at most 50', async () => {
    const put = vi.spyOn(apiClient, 'put').mockImplementation(async (_url, body: any) => ({
      data: {
        message: 'ok',
        files: (body as FormData).getAll('files').map((f) => ({ original_name: (f as File).name })),
      },
    }));
    const files = Array.from({ length: 120 }, (_, i) => sized(`${i}.stl`, 1000));
    const res = await uploadFiles(files);
    expect(put.mock.calls.map(([, body]) => (body as FormData).getAll('files').length)).toEqual([50, 50, 20]);
    expect(res.files.map((f) => f.original_name)).toEqual(files.map((f) => f.name));
  });

  it('the DFM checks refuse a 31 MB file before any request', async () => {
    const post = vi.spyOn(apiClient, 'post');
    await expect(analyzeDFM(sized('big.stl', 31_000_000))).rejects.toThrow(FILE_TOO_LARGE_MESSAGE);
    expect(post).not.toHaveBeenCalled();
    await expect(analyzeDfm({ file: sized('big.stl', 31_000_000) } as any)).rejects.toThrow(FILE_TOO_LARGE_MESSAGE);
  });
});
