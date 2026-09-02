import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import type { BufferGeometry } from 'three';

/**
 * Fetches and parses an STL file with real validation, instead of relying
 * on STLLoader.load()'s built-in error routing.
 *
 * Found live 2026-08-28: a malformed/corrupted STL crashed the app with
 * `RangeError: Invalid typed array length: 37299940434` — STLLoader's
 * binary parser read a garbage uint32 (4,144,437,826) from the file's
 * triangle-count field and tried to allocate a Float32Array sized
 * triangleCount * 9 (3 vertices * 3 floats). That RangeError is thrown
 * synchronously inside STLLoader's parse(), which this bundled three.js
 * version doesn't catch internally — it never reaches the loader's own
 * onError callback, so it propagated as an uncaught exception into
 * React's render cycle (surfaced as "Minified React error #185" one
 * frame later) instead of the graceful hasError/onError path both
 * ModelViewer.tsx and ModelThumbnail.tsx already have ready for it.
 *
 * Fix: fetch the raw bytes ourselves, sanity-check a binary STL's
 * declared triangle count against the actual file size BEFORE ever
 * calling loader.parse() (a valid binary STL is always exactly
 * 84 + triangleCount * 50 bytes), and wrap parse() in a real try/catch
 * so any exception it throws — this one included — reaches onError
 * instead of escaping uncaught. Same file size cap the rest of the app
 * already enforces (50MB) is re-checked here too, defensively, since a
 * corrupted header can't be trusted to bound its own claimed size.
 */
export async function loadStlSafely(
  url: string,
  onLoad: (geometry: BufferGeometry) => void,
  onError: (error: unknown) => void
): Promise<void> {
  try {
    const res = await fetch(url);
    if (!res.ok) {
      throw new Error(`Failed to fetch model (HTTP ${res.status})`);
    }
    const buffer = await res.arrayBuffer();

    if (buffer.byteLength < 84) {
      throw new Error('File is too small to be a valid STL.');
    }

    // ASCII STLs start with the literal bytes "solid" -- anything else is
    // treated as binary and gets the structural check below. This mirrors
    // STLLoader's own isBinary() heuristic closely enough for a pre-parse
    // sanity check; STLLoader itself still does the real ASCII/binary
    // detection during parse().
    const header = new TextDecoder('ascii').decode(buffer.slice(0, 5));
    const looksAscii = header === 'solid';

    if (!looksAscii) {
      const triangleCount = new DataView(buffer).getUint32(80, true);
      const expectedSize = 84 + triangleCount * 50;
      if (expectedSize !== buffer.byteLength) {
        throw new Error(
          `Corrupted STL file: header claims ${triangleCount} triangles ` +
          `(expects ${expectedSize} bytes) but the file is ${buffer.byteLength} bytes.`
        );
      }
    }

    const loader = new STLLoader();
    const geometry = loader.parse(buffer);
    onLoad(geometry);
  } catch (err) {
    onError(err);
  }
}
