import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import type { BufferGeometry } from 'three';
import { preflightStlBuffer } from './stlPreflight';

/**
 * Fetches and parses an STL file with real validation, instead of relying
 * on STLLoader.load()'s built-in error routing.
 */
export const MAX_MODEL_TRIANGLES = 3_000_000;

export class StlFetchError extends Error {
  constructor(readonly status: number) {
    super(`Failed to fetch model (HTTP ${status})`);
    this.name = 'StlFetchError';
  }
}

// Global cache for STL ArrayBuffers to prevent duplicate fetches when 
// ModelThumbnail and ModelViewer both request the same file simultaneously.
const bufferPromiseCache = new Map<string, Promise<ArrayBuffer>>();

/** Starts (or joins) the download of an STL; the bytes aren't kept after. */
export function fetchStlBuffer(url: string): Promise<ArrayBuffer> {
  let bufferPromise = bufferPromiseCache.get(url);
  if (!bufferPromise) {
    bufferPromise = fetch(url).then(async (res) => {
      if (!res.ok) {
        throw new StlFetchError(res.status);
      }
      return res.arrayBuffer();
    }).finally(() => {
      if (bufferPromiseCache.get(url) === bufferPromise) {
        bufferPromiseCache.delete(url); // Don't retain the buffer in memory
      }
    });
    bufferPromiseCache.set(url, bufferPromise);
  }
  return bufferPromise;
}

export async function loadStlSafely(
  url: string,
  onLoad: (geometry: BufferGeometry) => void,
  onError: (error: unknown) => void,
  // A download the caller already started (fetchStlBuffer).
  download?: Promise<ArrayBuffer>,
): Promise<void> {
  try {
    const buffer = await (download ?? fetchStlBuffer(url));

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
