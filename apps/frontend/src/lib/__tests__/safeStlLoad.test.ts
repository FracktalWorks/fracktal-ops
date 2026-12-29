import { describe, it, expect, vi, afterEach } from 'vitest';
import { isTerminalStlError, loadStlSafely, missingFileMessage } from '../safeStlLoad';

function makeCorruptedBinaryStl(triangleCount: number, actualByteLength: number): ArrayBuffer {
  const buf = new ArrayBuffer(actualByteLength);
  const view = new DataView(buf);
  // Bytes 0-79 are an arbitrary 80-byte header (left as zeros here).
  // Bytes 80-83 are the (possibly garbage) triangle count, little-endian.
  view.setUint32(80, triangleCount, true);
  return buf;
}

describe('loadStlSafely', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('rejects a corrupted binary STL (garbage triangle count) before ever calling the parser', async () => {
    // Reproduces the exact live crash: header claims 4,144,437,826
    // triangles (garbage), but the actual file is a normal small size —
    // STLLoader's real parser would try to allocate a
    // Float32Array(4_144_437_826 * 9) and throw
    // "RangeError: Invalid typed array length: 37299940434".
    const garbageTriangleCount = 4_144_437_826;
    const buffer = makeCorruptedBinaryStl(garbageTriangleCount, 1024);

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      arrayBuffer: () => Promise.resolve(buffer),
    }));

    const onLoad = vi.fn();
    const onError = vi.fn();

    await loadStlSafely('https://example.com/corrupted.stl', onLoad, onError);

    expect(onLoad).not.toHaveBeenCalled();
    expect(onError).toHaveBeenCalledTimes(1);
    const err = onError.mock.calls[0][0] as Error;
    expect(err.message).toMatch(/Corrupted STL/i);
    expect(err.message).toMatch(/4144437826/);
  });

  it('rejects a file too small to contain a valid STL header', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      arrayBuffer: () => Promise.resolve(new ArrayBuffer(10)),
    }));

    const onLoad = vi.fn();
    const onError = vi.fn();

    await loadStlSafely('https://example.com/tiny.stl', onLoad, onError);

    expect(onLoad).not.toHaveBeenCalled();
    expect(onError).toHaveBeenCalledTimes(1);
    expect((onError.mock.calls[0][0] as Error).message).toMatch(/too small/i);
  });

  it('parses a genuinely valid binary STL successfully', async () => {
    // One real triangle: 84-byte header/count + 50 bytes of triangle data.
    const triangleCount = 1;
    const byteLength = 84 + triangleCount * 50;
    const buffer = makeCorruptedBinaryStl(triangleCount, byteLength);
    const view = new DataView(buffer);
    // Normal (12 bytes) + 3 vertices (36 bytes) -- leave as zeros, a
    // degenerate triangle, but structurally valid so STLLoader.parse()
    // doesn't reject it; this test only cares that validation passes
    // and the real parser gets invoked.
    void view;

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      arrayBuffer: () => Promise.resolve(buffer),
    }));

    const onLoad = vi.fn();
    const onError = vi.fn();

    await loadStlSafely('https://example.com/valid.stl', onLoad, onError);

    expect(onError).not.toHaveBeenCalled();
    expect(onLoad).toHaveBeenCalledTimes(1);
  });

  it('surfaces a fetch failure via onError instead of throwing', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 404 }));

    const onLoad = vi.fn();
    const onError = vi.fn();

    await loadStlSafely('https://example.com/missing.stl', onLoad, onError);

    expect(onLoad).not.toHaveBeenCalled();
    expect(onError).toHaveBeenCalledTimes(1);
    expect((onError.mock.calls[0][0] as Error).message).toMatch(/404/);
  });

  it('rejects a binary STL exceeding MAX_MODEL_TRIANGLES before invoking loader', async () => {
    const hugeCount = 3_500_000;
    const byteLength = 84 + hugeCount * 50;
    const buffer = makeCorruptedBinaryStl(hugeCount, byteLength);

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      arrayBuffer: () => Promise.resolve(buffer),
    }));

    const onLoad = vi.fn();
    const onError = vi.fn();

    await loadStlSafely('https://example.com/oversized.stl', onLoad, onError);

    expect(onLoad).not.toHaveBeenCalled();
    expect(onError).toHaveBeenCalledTimes(1);
    const err = onError.mock.calls[0][0] as Error;
    expect(err.message).toMatch(/3,500,000/);
    expect(err.message).toMatch(/limit/i);
  });

  it('detects binary STL starting with "solid" and rejects if exceeding triangle limit', async () => {
    const hugeCount = 3_500_000;
    const byteLength = 84 + hugeCount * 50;
    const buf = new ArrayBuffer(byteLength);
    const u8 = new Uint8Array(buf);
    const encoder = new TextEncoder();
    u8.set(encoder.encode('solid Blender CAD'));
    u8[20] = 0; // null byte marks it as binary
    const view = new DataView(buf);
    view.setUint32(80, hugeCount, true);

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      arrayBuffer: () => Promise.resolve(buf),
    }));

    const onLoad = vi.fn();
    const onError = vi.fn();

    await loadStlSafely('https://example.com/blender_solid.stl', onLoad, onError);

    expect(onLoad).not.toHaveBeenCalled();
    expect(onError).toHaveBeenCalledTimes(1);
    const err = onError.mock.calls[0][0] as Error;
    expect(err.message).toMatch(/3,500,000/);
  });

  // Thumbnails start their download early and hand it in (2026-10-26).
  it('uses a download the caller already started instead of fetching again', async () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal('fetch', fetchSpy);
    const onError = vi.fn();
    await loadStlSafely('https://example.com/early.stl', vi.fn(), onError, Promise.resolve(new ArrayBuffer(10)));
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(onError).toHaveBeenCalledTimes(1); // the 10-byte file itself is invalid
  });
});

// A file deleted under the retention policy: its record still links to it,
// and the 404 says why. That reason reaches the UI once, with no retry.
describe('a file that is no longer stored', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const reason = 'This file was deleted under our retention policy: model files are kept 35 days after the last quote or a cancellation, and 21 days after delivery. Upload the file again to quote or order it.';

  async function load404(body: unknown) {
    const fetchSpy = vi.fn().mockResolvedValue({ ok: false, status: 404, json: () => Promise.resolve(body) });
    vi.stubGlobal('fetch', fetchSpy);
    const onError = vi.fn();
    await loadStlSafely(`https://example.com/api/files/quote/${Math.random()}.stl`, vi.fn(), onError);
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    return onError.mock.calls[0][0];
  }

  it("carries the server's reason when the 404 is marked deleted_by_retention, and is terminal", async () => {
    const err = await load404({ detail: { code: 'deleted_by_retention', message: reason } });
    expect(isTerminalStlError(err)).toBe(true);
    expect(missingFileMessage(err)).toBe(reason);
  });

  it('has no message for a 404 without the marker, even if its text mentions retention', async () => {
    expect(missingFileMessage(await load404({ detail: 'File not found in storage.' }))).toBeNull();
    expect(missingFileMessage(await load404({ detail: reason }))).toBeNull();
    expect(missingFileMessage(await load404({ detail: { code: 'other', message: reason } }))).toBeNull();
  });

  it('has no message when the 404 body is not JSON, or for other errors', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: false,
      status: 404,
      json: () => Promise.reject(new SyntaxError('not json')),
    }));
    const onError = vi.fn();
    await loadStlSafely('https://example.com/api/files/quote/gone.stl', vi.fn(), onError);
    expect(isTerminalStlError(onError.mock.calls[0][0])).toBe(true);
    expect(missingFileMessage(onError.mock.calls[0][0])).toBeNull();
    expect(missingFileMessage(new Error('boom'))).toBeNull();
  });
});
