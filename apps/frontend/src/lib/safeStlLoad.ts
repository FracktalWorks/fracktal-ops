import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import type { BufferGeometry } from 'three';
import { preflightStlBuffer } from './stlPreflight';

/**
 * Fetches and parses an STL file with real validation, instead of relying
 * on STLLoader.load()'s built-in error routing.
 */
export const MAX_MODEL_TRIANGLES = 3_000_000;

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
