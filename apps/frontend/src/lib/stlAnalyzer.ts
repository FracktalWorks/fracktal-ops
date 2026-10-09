import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import * as THREE from 'three';
import { preflightStlBuffer } from './stlPreflight';

export type STLAnalysisErrorCode =
  | 'PARSE_FAILED'
  | 'EMPTY_FILE'
  | 'TOO_SMALL'
  | 'CORRUPTED_HEADER'
  | 'TRIANGLE_LIMIT'
  | 'DEGENERATE_GEOMETRY'
  | 'UNSUPPORTED_FORMAT';

export type STLAnalysisResult =
  | {
      ok: true;
      volumeMm3: number;
      surfaceAreaMm2: number;
      boundingBox: [number, number, number]; // [x, y, z] in mm
      triangleCount: number;
      /**
       * Legacy client heuristic: positive divergence volume indicates a closed orientation.
       * NOTE: This is NOT authoritative topological manifoldness or watertightness.
       */
      isManifold: boolean;
      geometryHash: string;
      error?: undefined;
    }
  | {
      ok: false;
      error: {
        code: STLAnalysisErrorCode;
        message: string;
      };
    };

/**
 * Generate a fast hash from geometry vertex data using a simple
 * FNV-1a–inspired accumulator. Good enough for duplicate detection.
 */
function computeGeometryHash(positions: THREE.BufferAttribute | THREE.InterleavedBufferAttribute): string {
  let h = 0x811c9dc5; // FNV offset basis
  const count = Math.min(positions.count, 512); // sample first 512 vertices for speed
  for (let i = 0; i < count; i++) {
    const x = positions.getX(i);
    const y = positions.getY(i);
    const z = positions.getZ(i);
    // Quantise to 0.01mm to avoid floating-point noise
    const qx = Math.round(x * 100);
    const qy = Math.round(y * 100);
    const qz = Math.round(z * 100);
    h ^= qx; h = Math.imul(h, 0x01000193);
    h ^= qy; h = Math.imul(h, 0x01000193);
    h ^= qz; h = Math.imul(h, 0x01000193);
  }
  return (h >>> 0).toString(16).padStart(8, '0') + positions.count.toString(16).padStart(4, '0');
}

/**
 * Analyse an STL file with three.js STLLoader and return real geometric measurements.
 * Validates file headers via shared preflight logic before full parsing.
 * Never fabricates dummy or random dimensions on parsing failure.
 *
 * @param file  The raw `File` object dropped / selected by the user.
 * @returns     A promise that resolves with the discriminated union STLAnalysisResult.
 */
export function analyzeSTLFile(file: File): Promise<STLAnalysisResult> {
  return new Promise((resolve) => {
    const ext = file.name.split('.').pop()?.toLowerCase();

    // Only STL files can be parsed client-side with STLLoader
    if (ext !== 'stl') {
      resolve({
        ok: false,
        error: {
          code: 'UNSUPPORTED_FORMAT',
          message: `Client-side geometry analysis is not available for .${ext || 'unknown'} files.`,
        },
      });
      return;
    }

    const reader = new FileReader();

    reader.onload = (event) => {
      try {
        const arrayBuffer = event.target?.result as ArrayBuffer;
        if (!arrayBuffer) {
          resolve({
            ok: false,
            error: {
              code: 'EMPTY_FILE',
              message: 'The file could not be read or is empty.',
            },
          });
          return;
        }

        // Shared browser-safe preflight check
        const preflight = preflightStlBuffer(arrayBuffer);
        if (!preflight.ok) {
          resolve({
            ok: false,
            error: {
              code: preflight.errorCode || 'PARSE_FAILED',
              message: preflight.errorMessage || 'Invalid STL file header.',
            },
          });
          return;
        }

        const loader = new STLLoader();
        const geometry = loader.parse(arrayBuffer);

        geometry.computeBoundingBox();
        geometry.computeVertexNormals();

        const positions = geometry.getAttribute('position');
        if (!positions || positions.count === 0) {
          geometry.dispose();
          resolve({
            ok: false,
            error: {
              code: 'PARSE_FAILED',
              message: 'The STL file has no vertices or faces.',
            },
          });
          return;
        }

        const triangleCount = positions.count / 3;

        // --- Bounding box (in original STL units, usually mm) ---
        const box = geometry.boundingBox!;
        const size = new THREE.Vector3();
        box.getSize(size);
        const boundingBox: [number, number, number] = [
          parseFloat(size.x.toFixed(2)),
          parseFloat(size.y.toFixed(2)),
          parseFloat(size.z.toFixed(2)),
        ];

        // --- Surface area (sum of triangle areas) ---
        let surfaceArea = 0;
        const v0 = new THREE.Vector3();
        const v1 = new THREE.Vector3();
        const v2 = new THREE.Vector3();
        const edge1 = new THREE.Vector3();
        const edge2 = new THREE.Vector3();

        for (let i = 0; i < positions.count; i += 3) {
          v0.set(positions.getX(i), positions.getY(i), positions.getZ(i));
          v1.set(positions.getX(i + 1), positions.getY(i + 1), positions.getZ(i + 1));
          v2.set(positions.getX(i + 2), positions.getY(i + 2), positions.getZ(i + 2));

          edge1.subVectors(v1, v0);
          edge2.subVectors(v2, v0);
          surfaceArea += edge1.cross(edge2).length() / 2;
        }

        // --- Volume (signed volume via divergence theorem) ---
        let volume = 0;
        for (let i = 0; i < positions.count; i += 3) {
          const x1 = positions.getX(i);
          const y1 = positions.getY(i);
          const z1 = positions.getZ(i);
          const x2 = positions.getX(i + 1);
          const y2 = positions.getY(i + 1);
          const z2 = positions.getZ(i + 1);
          const x3 = positions.getX(i + 2);
          const y3 = positions.getY(i + 2);
          const z3 = positions.getZ(i + 2);

          volume += (x1 * (y2 * z3 - z2 * y3) + y1 * (z2 * x3 - x2 * z3) + z1 * (x2 * y3 - y2 * x3)) / 6.0;
        }
        volume = Math.abs(volume); // mm³

        // Legacy client heuristic (non-authoritative)
        const isManifold = volume > 0.001;

        // Geometry hash for duplicate detection
        const geometryHash = computeGeometryHash(positions);

        // Clean up Three.js buffers
        geometry.dispose();

        const volumeMm3 = parseFloat(volume.toFixed(2));
        const surfaceAreaMm2 = parseFloat(surfaceArea.toFixed(2));

        if (
          !Number.isFinite(volumeMm3) ||
          !Number.isFinite(surfaceAreaMm2) ||
          !boundingBox.every(Number.isFinite)
        ) {
          resolve({
            ok: false,
            error: {
              code: 'DEGENERATE_GEOMETRY',
              message: 'Geometry computation produced non-finite dimensions (degenerate or self-intersecting mesh).',
            },
          });
          return;
        }

        resolve({
          ok: true,
          volumeMm3,
          surfaceAreaMm2,
          boundingBox,
          triangleCount,
          isManifold,
          geometryHash,
        });
      } catch (err) {
        console.error('STL analysis failed:', err);
        resolve({
          ok: false,
          error: {
            code: 'PARSE_FAILED',
            message: err instanceof Error ? err.message : 'Failed to parse STL geometry.',
          },
        });
      }
    };

    reader.onerror = () => {
      resolve({
        ok: false,
        error: {
          code: 'PARSE_FAILED',
          message: 'FileReader failed to read the file.',
        },
      });
    };

    reader.readAsArrayBuffer(file);
  });
}
