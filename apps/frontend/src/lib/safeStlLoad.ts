import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import type { BufferGeometry } from 'three';
import { preflightStlBuffer } from './stlPreflight';

/**
 * Fetches and parses an STL file with real validation, instead of relying
 * on STLLoader.load()'s built-in error routing.
 */
export const MAX_MODEL_TRIANGLES = 3_000_000;

// Global cache for STL ArrayBuffers to prevent duplicate fetches when 
// ModelThumbnail and ModelViewer both request the same file simultaneously.
const bufferPromiseCache = new Map<string, Promise<ArrayBuffer>>();

export async function loadStlSafely(
  url: string,
  onLoad: (geometry: BufferGeometry) => void,
  onError: (error: unknown) => void
): Promise<void> {
  try {
    let bufferPromise = bufferPromiseCache.get(url);
    if (!bufferPromise) {
      bufferPromise = fetch(url).then(async (res) => {
        if (!res.ok) {
          throw new Error(`Failed to fetch model (HTTP ${res.status})`);
        }
        return res.arrayBuffer();
      }).finally(() => {
        if (bufferPromiseCache.get(url) === bufferPromise) {
          bufferPromiseCache.delete(url); // Don't retain the buffer in memory
        }
      });
      bufferPromiseCache.set(url, bufferPromise);
    }
    
    const buffer = await bufferPromise;

    const preflight = preflightStlBuffer(buffer, MAX_MODEL_TRIANGLES);
    if (!preflight.ok) {
      throw new Error(preflight.errorMessage || 'Invalid STL file.');
    }

    const loader = new STLLoader();
    const geometry = loader.parse(buffer);
    onLoad(geometry);
  } catch (err) {
    onError(err);
  }
}
