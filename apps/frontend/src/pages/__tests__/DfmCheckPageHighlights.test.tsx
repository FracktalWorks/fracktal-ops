import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup } from '@testing-library/react';
import * as THREE from 'three';

// What the page hands the viewer, plus the real colour-buffer hook running on
// a small stand-in geometry: three.js runs in jsdom, WebGL doesn't.
const viewer = vi.hoisted(() => ({
  geometry: null as THREE.BufferGeometry | null,
  props: [] as any[],
}));

vi.mock('@/components/quote/ModelViewer', async () => {
  const { useFaceHighlightColors } = await vi.importActual<
    typeof import('@/components/quote/useFaceHighlightColors')
  >('@/components/quote/useFaceHighlightColors');
  return {
    ModelViewer: (props: any) => {
      viewer.props.push(props);
      useFaceHighlightColors(viewer.geometry, props.highlights);
      return <div data-testid="viewer" />;
    },
  };
});

const mockAnalyzeDfm = vi.fn();
vi.mock('@/lib/dfmCheckerApi', () => ({
  analyzeDfm: (...args: any[]) => mockAnalyzeDfm(...args),
}));

import DfmCheckPage from '../DfmCheckPage';
import { BASE_MESH_COLOR } from '@/components/quote/useFaceHighlightColors';
import { MARKER_KIND_COLORS } from '@/components/quote/modelViewerTypes';

const FACE_COUNT = 4;

function makeGeometry(): THREE.BufferGeometry {
  const g = new THREE.BufferGeometry();
  const positions = new Float32Array(FACE_COUNT * 9);
  for (let i = 0; i < positions.length; i++) positions[i] = i;
  g.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  return g;
}

function makeReport(simplified: boolean) {
  return {
    score: 72,
    checks: [{ name: 'Overhang', verdict: 'warn', detail: '12% of the surface overhangs.' }],
    mesh_integrity: {
      triangle_count: simplified ? 400_000 : FACE_COUNT,
      hole_locations: [],
      degenerate_face_locations: [],
      degenerate_face_indices: [],
      non_manifold_face_indices: [],
      simplified_for_analysis: simplified,
      analysis_triangle_count: simplified ? 250_000 : null,
    },
    overhang: {
      overhang_face_centroids: [[1, 2, 3]],
      overhang_face_indices: [1],
    },
    auto_orient: null,
    recommendations: [],
  };
}

/** The colour of one face's first vertex in the geometry's current buffer. */
function faceColor(face: number): [number, number, number] | null {
  const attr = viewer.geometry!.getAttribute('color');
  if (!attr) return null;
  return [attr.getX(face * 3), attr.getY(face * 3), attr.getZ(face * 3)];
}

function rgb(hex: string): [number, number, number] {
  const c = new THREE.Color(hex);
  return Array.from(new Float32Array([c.r, c.g, c.b])) as [number, number, number]; // buffer precision
}

async function uploadAndSelectOverhang(report: ReturnType<typeof makeReport>) {
  mockAnalyzeDfm.mockResolvedValue(report);
  const utils = render(<DfmCheckPage />);
  const input = utils.container.querySelector('input[type="file"]') as HTMLInputElement;
  const file = new File(['solid x'], 'part.stl', { type: 'model/stl' });
  fireEvent.change(input, { target: { files: [file] } });
  fireEvent.click(await screen.findByRole('button', { name: /Overhang/ }));
  await screen.findByTestId('viewer');
  return utils;
}

function lastProps() {
  return viewer.props[viewer.props.length - 1];
}

describe('DfmCheckPage face highlights', () => {
  let setAttribute: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    viewer.geometry = makeGeometry();
    viewer.props = [];
    setAttribute = vi.spyOn(viewer.geometry, 'setAttribute');
    mockAnalyzeDfm.mockReset();
    // jsdom has no object URLs.
    (URL as any).createObjectURL = vi.fn(() => 'blob:part');
  });

  afterEach(() => cleanup());

  it('paints the selected check’s faces for a normal report', async () => {
    await uploadAndSelectOverhang(makeReport(false));

    expect(lastProps().highlights).toEqual([
      { faceIndices: [1], color: MARKER_KIND_COLORS.overhang },
    ]);
    expect(faceColor(1)).toEqual(rgb(MARKER_KIND_COLORS.overhang));
    expect(faceColor(0)).toEqual(rgb(BASE_MESH_COLOR));
    expect(screen.queryByText(/Highlights hidden/)).toBeNull();
  });

  it('paints no faces for a simplified report, keeps the markers, and says why', async () => {
    await uploadAndSelectOverhang(makeReport(true));

    expect(lastProps().highlights).toBeUndefined();
    for (let f = 0; f < FACE_COUNT; f++) expect(faceColor(f)).toEqual(rgb(BASE_MESH_COLOR));
    expect(lastProps().markers).toEqual([{ position: [1, 2, 3], kind: 'overhang' }]);
    expect(
      screen.getByText('Highlights hidden: this model was simplified for analysis.'),
    ).toBeInTheDocument();
  });

  it('does not rebuild the colour buffer when the page re-renders with the same report', async () => {
    const { rerender } = await uploadAndSelectOverhang(makeReport(false));
    const colourBuilds = () => setAttribute.mock.calls.filter(([name]) => name === 'color').length;
    const before = colourBuilds();
    const rendersBefore = viewer.props.length;

    rerender(<DfmCheckPage />);
    rerender(<DfmCheckPage />);

    expect(viewer.props.length).toBeGreaterThan(rendersBefore); // the viewer did re-render
    expect(lastProps().highlights).toBe(viewer.props[rendersBefore - 1].highlights);
    expect(lastProps().markers).toBe(viewer.props[rendersBefore - 1].markers);
    expect(colourBuilds()).toBe(before);
  });
});
