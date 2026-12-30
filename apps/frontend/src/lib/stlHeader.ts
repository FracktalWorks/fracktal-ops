import type { STLAnalysisResult } from './stlAnalyzer';

// Header-only look at a very large STL (direct uploads, up to 300 MB): the
// full parse in stlAnalyzer.ts would hold the whole file plus its geometry
// in memory, and its 3M-triangle preflight refuses such files anyway. Reads
// the first 4 KB only. Volume and size come later from the server.

export type StlHeaderResult =
  | { ok: true; format: 'binary' | 'ascii'; triangleCount: number; geometryHash: string }
  | { ok: false; message: string };

export async function inspectStlHeader(file: File): Promise<StlHeaderResult> {
  const head = new Uint8Array(await file.slice(0, 4096).arrayBuffer());
  const text = new TextDecoder('ascii').decode(head);
  const looksAscii = text.trimStart().toLowerCase().startsWith('solid') && !head.includes(0) && /\bfacet\b/i.test(text);
  // A cheap identity for duplicate detection: size + the first bytes.
  let h = 0x811c9dc5;
  for (const b of head.subarray(0, 512)) { h ^= b; h = Math.imul(h, 0x01000193); }
  const geometryHash = `L${(h >>> 0).toString(16).padStart(8, '0')}${file.size.toString(16)}`;
  if (looksAscii) return { ok: true, format: 'ascii', triangleCount: 0, geometryHash };
  if (head.length >= 84) {
    const count = new DataView(head.buffer, head.byteOffset, head.byteLength).getUint32(80, true);
    if (count > 0 && 84 + count * 50 <= file.size) {
      return { ok: true, format: 'binary', triangleCount: count, geometryHash };
    }
  }
  return { ok: false, message: "This file couldn't be read as an STL." };
}

/** inspectStlHeader in stlAnalyzer's result shape. No volume or size: zero
 *  until the server reads the file (the bounding box comes back from the
 *  direct upload's complete call). */
export async function analyzeLargeStlFile(file: File): Promise<STLAnalysisResult> {
  const head = await inspectStlHeader(file);
  if (head.ok === false) return { ok: false, error: { code: 'PARSE_FAILED', message: head.message } };
  return {
    ok: true,
    volumeMm3: 0,
    surfaceAreaMm2: 0,
    boundingBox: [0, 0, 0],
    triangleCount: head.triangleCount,
    isManifold: true,
    geometryHash: head.geometryHash,
  };
}
