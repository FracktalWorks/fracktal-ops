import { useEffect, useMemo } from 'react';
import * as THREE from 'three';
import type { FaceHighlight } from './modelViewerTypes';

export const BASE_MESH_COLOR = '#14b8a6';

/** Per-vertex colours for a non-indexed (STLLoader) geometry: every vertex
 * the base teal, then each highlight group's faces in its own colour. Each
 * face's 3 vertices are its own, so colouring one face can't bleed into a
 * neighbour. Out-of-range indices are skipped. */
export function buildFaceHighlightColors(
  vertexCount: number,
  highlights: FaceHighlight[] | null | undefined,
): Float32Array {
  const base = new THREE.Color(BASE_MESH_COLOR);
  const colors = new Float32Array(vertexCount * 3);
  for (let i = 0; i < vertexCount; i++) {
    colors[i * 3] = base.r;
    colors[i * 3 + 1] = base.g;
    colors[i * 3 + 2] = base.b;
  }
  if (!highlights || highlights.length === 0) return colors;

  const faceCount = vertexCount / 3;
  for (const group of highlights) {
    // An older server can omit a face-index field: skip that group.
    if (!Array.isArray(group.faceIndices)) continue;
    const hColor = new THREE.Color(group.color);
    for (const faceIdx of group.faceIndices) {
      if (faceIdx < 0 || faceIdx >= faceCount) continue;
      const base3 = faceIdx * 3;
      for (let v = 0; v < 3; v++) {
        const vi = (base3 + v) * 3;
        colors[vi] = hColor.r;
        colors[vi + 1] = hColor.g;
        colors[vi + 2] = hColor.b;
      }
    }
  }
  return colors;
}

/** Bounding box and normals, once per geometry rather than on every render.
 * Runs during render (useMemo) so drei's Center still sees a fresh box. */
export function usePreparedGeometry(geometry: THREE.BufferGeometry | null): void {
  useMemo(() => {
    if (!geometry) return;
    geometry.computeBoundingBox();
    geometry.computeVertexNormals();
  }, [geometry]);
}

/** Bakes the highlight colours into the geometry's `color` attribute. Rebuilt
 * only when the geometry or the highlights array changes, so callers must
 * pass a memoised `highlights` (a new array each render rebuilds the whole
 * full-mesh buffer each render). */
export function useFaceHighlightColors(
  geometry: THREE.BufferGeometry | null,
  highlights: FaceHighlight[] | null | undefined,
): void {
  useEffect(() => {
    if (!geometry) return;
    const positionAttr = geometry.getAttribute('position');
    if (!positionAttr) return;
    const colors = buildFaceHighlightColors(positionAttr.count, highlights);
    geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
    geometry.attributes.color.needsUpdate = true;
  }, [geometry, highlights]);
}
