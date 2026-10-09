import { describe, it, expect } from 'vitest';
import { preflightStlBuffer } from '../stlPreflight';

describe('preflightStlBuffer', () => {
  it('rejects an empty buffer with EMPTY_FILE', () => {
    const buf = new ArrayBuffer(0);
    const result = preflightStlBuffer(buf);
    expect(result.ok).toBe(false);
    expect(result.errorCode).toBe('EMPTY_FILE');
  });

  it('rejects a buffer smaller than 84 bytes that is not ASCII with TOO_SMALL', () => {
    const buf = new ArrayBuffer(50);
    const result = preflightStlBuffer(buf);
    expect(result.ok).toBe(false);
    expect(result.errorCode).toBe('TOO_SMALL');
  });

  it('rejects corrupted binary STL declaring wrong size with CORRUPTED_HEADER', () => {
    // 84 bytes header claiming 100 triangles (expected: 84 + 100 * 50 = 5084 bytes)
    const buf = new ArrayBuffer(200);
    const view = new DataView(buf);
    view.setUint32(80, 100, true);

    const result = preflightStlBuffer(buf);
    expect(result.ok).toBe(false);
    expect(result.errorCode).toBe('CORRUPTED_HEADER');
  });

  it('rejects binary STL exceeding maxTriangles with TRIANGLE_LIMIT', () => {
    const triangles = 3_500_000;
    const expectedSize = 84 + triangles * 50;
    // We don't allocate 175MB in test, but simulate preflight on exact expected size
    // For test efficiency, set maxTriangles to 50
    const testTriangles = 60;
    const size = 84 + testTriangles * 50;
    const buf = new ArrayBuffer(size);
    const view = new DataView(buf);
    view.setUint32(80, testTriangles, true);

    const result = preflightStlBuffer(buf, 50);
    expect(result.ok).toBe(false);
    expect(result.errorCode).toBe('TRIANGLE_LIMIT');
  });

  it('accepts valid binary STL with exact size', () => {
    const triangles = 2;
    const size = 84 + triangles * 50;
    const buf = new ArrayBuffer(size);
    const view = new DataView(buf);
    view.setUint32(80, triangles, true);

    const result = preflightStlBuffer(buf);
    expect(result.ok).toBe(true);
    expect(result.format).toBe('binary');
    expect(result.triangleCount).toBe(2);
  });

  it('accepts valid ASCII STL starting with solid', () => {
    const text = 'solid cube\nfacet normal 0 0 0\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid cube';
    const encoder = new TextEncoder();
    const encoded = encoder.encode(text);
    const result = preflightStlBuffer(encoded.buffer);
    expect(result.ok).toBe(true);
    expect(result.format).toBe('ascii');
  });
});
