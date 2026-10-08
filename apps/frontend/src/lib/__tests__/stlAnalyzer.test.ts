import { describe, it, expect } from 'vitest';
import { analyzeSTLFile } from '../stlAnalyzer';

describe('analyzeSTLFile', () => {
  it('rejects non-STL files with UNSUPPORTED_FORMAT', async () => {
    const file = new File(['dummy data'], 'model.step', { type: 'application/step' });
    const result = await analyzeSTLFile(file);
    expect(result.ok).toBe(false);
    if (!result.ok && result.error) {
      expect(result.error.code).toBe('UNSUPPORTED_FORMAT');
    }
  });

  it('rejects empty STL files without fabricating random dimensions', async () => {
    const file = new File([], 'empty.stl', { type: 'application/octet-stream' });
    const result = await analyzeSTLFile(file);
    expect(result.ok).toBe(false);
    if (!result.ok && result.error) {
      expect(result.error.code).toBe('EMPTY_FILE');
    }
  });

  it('rejects corrupted binary header STL without fabricating fake volume', async () => {
    // 100 bytes declaring 1,000,000 triangles
    const buf = new ArrayBuffer(100);
    const view = new DataView(buf);
    view.setUint32(80, 1_000_000, true);
    const file = new File([buf], 'corrupted.stl', { type: 'application/octet-stream' });

    const result = await analyzeSTLFile(file);
    expect(result.ok).toBe(false);
    if (!result.ok && result.error) {
      expect(result.error.code).toBe('CORRUPTED_HEADER');
    }
  });

  it('parses a valid ASCII STL and returns ok: true with geometry metrics', async () => {
    const asciiStl = `solid test
facet normal 0 0 1
  outer loop
    vertex 0 0 0
    vertex 10 0 0
    vertex 0 10 0
  endloop
endfacet
endsolid test`;
    const file = new File([asciiStl], 'triangle.stl', { type: 'application/octet-stream' });
    const result = await analyzeSTLFile(file);

    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(result.triangleCount).toBe(1);
      expect(result.boundingBox).toBeDefined();
      expect(result.geometryHash).toBeDefined();
    }
  });
});
