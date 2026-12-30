import { describe, it, expect, vi } from 'vitest';
import { renderHook } from '@testing-library/react';
import * as THREE from 'three';
import {
  BASE_MESH_COLOR,
  buildFaceHighlightColors,
  useFaceHighlightColors,
  usePreparedGeometry,
} from '../useFaceHighlightColors';
import type { FaceHighlight } from '../modelViewerTypes';

function makeGeometry(faces: number): THREE.BufferGeometry {
  const g = new THREE.BufferGeometry();
  const positions = new Float32Array(faces * 9);
  for (let i = 0; i < positions.length; i++) positions[i] = (i * 7) % 11;
  g.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  return g;
}

function rgb(hex: string): number[] {
  const c = new THREE.Color(hex);
  return Array.from(new Float32Array([c.r, c.g, c.b])) as [number, number, number]; // buffer precision
}

describe('buildFaceHighlightColors', () => {
  it('colours every vertex of each highlighted face and leaves the rest teal', () => {
    const colors = buildFaceHighlightColors(9, [{ faceIndices: [1, 7, -1], color: '#ff0000' }]);
    const vertex = (v: number) => Array.from(colors.slice(v * 3, v * 3 + 3));
    for (const v of [3, 4, 5]) expect(vertex(v)).toEqual(rgb('#ff0000'));
    for (const v of [0, 1, 2, 6, 7, 8]) expect(vertex(v)).toEqual(rgb(BASE_MESH_COLOR));
  });
});

describe('useFaceHighlightColors', () => {
  it('builds the colour buffer once per geometry/highlights pair, not per render', () => {
    const geometry = makeGeometry(3);
    const setAttribute = vi.spyOn(geometry, 'setAttribute');
    const highlights: FaceHighlight[] = [{ faceIndices: [0], color: '#ff0000' }];

    const { rerender } = renderHook(({ h }) => useFaceHighlightColors(geometry, h), {
      initialProps: { h: highlights as FaceHighlight[] | undefined },
    });
    rerender({ h: highlights });
    rerender({ h: highlights });
    expect(setAttribute).toHaveBeenCalledTimes(1);

    rerender({ h: undefined });
    expect(setAttribute).toHaveBeenCalledTimes(2);
    const attr = geometry.getAttribute('color');
    expect([attr.getX(0), attr.getY(0), attr.getZ(0)]).toEqual(rgb(BASE_MESH_COLOR));
  });
});

describe('usePreparedGeometry', () => {
  it('computes the bounding box and normals once per geometry', () => {
    const a = makeGeometry(2);
    const b = makeGeometry(2);
    const boxA = vi.spyOn(a, 'computeBoundingBox');
    const normalsA = vi.spyOn(a, 'computeVertexNormals');
    const normalsB = vi.spyOn(b, 'computeVertexNormals');

    const { rerender } = renderHook(({ g }) => usePreparedGeometry(g), { initialProps: { g: a } });
    rerender({ g: a });
    rerender({ g: a });
    expect(boxA).toHaveBeenCalledTimes(1);
    expect(normalsA).toHaveBeenCalledTimes(1);

    rerender({ g: b });
    expect(normalsB).toHaveBeenCalledTimes(1);
    expect(a.boundingBox).not.toBeNull();
  });
});
