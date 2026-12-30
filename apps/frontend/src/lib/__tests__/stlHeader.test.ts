import { describe, it, expect } from 'vitest';
import { analyzeLargeStlFile, inspectStlHeader } from '../stlHeader';

function binaryStl(triangles: number): File {
  const buf = new ArrayBuffer(84 + 50 * triangles);
  new DataView(buf).setUint32(80, triangles, true);
  return new File([buf], 'big.stl');
}

describe('inspectStlHeader (large files: header only)', () => {
  it('reads a binary STL\'s triangle count from its header', async () => {
    const res = await inspectStlHeader(binaryStl(1000));
    expect(res).toMatchObject({ ok: true, format: 'binary', triangleCount: 1000 });
  });

  it('accepts an ASCII STL', async () => {
    const res = await inspectStlHeader(new File(['solid a\n facet normal 0 0 1\n'], 'a.stl'));
    expect(res).toMatchObject({ ok: true, format: 'ascii' });
  });

  it('refuses a file whose header doesn\'t fit its size', async () => {
    const f = binaryStl(10);
    const truncated = new File([await f.slice(0, 200).arrayBuffer()], 'x.stl');
    expect((await inspectStlHeader(truncated)).ok).toBe(false);
  });

  it('gives stlAnalyzer\'s shape with no measured geometry', async () => {
    const res = await analyzeLargeStlFile(binaryStl(5));
    expect(res).toMatchObject({ ok: true, volumeMm3: 0, boundingBox: [0, 0, 0], triangleCount: 5 });
  });
});
