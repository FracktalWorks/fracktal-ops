import { describe, it, expect } from 'vitest';
import { frameThumbnail, sphereFitsFrustum } from '../thumbnailFraming';

// ModelThumbnail's camera: 45° vertical FOV, 256x192 render target.
const FOV = 45;
const ASPECT = 256 / 192;

// Bounding-sphere radius of a box after the framing's uniform scale.
const scaledRadius = (size: [number, number, number], scale: number) => 0.5 * Math.hypot(...size) * scale;

describe('frameThumbnail', () => {
  const shapes: Record<string, [number, number, number]> = {
    'cube 10 mm (was rendered cropped, 2026-09-24)': [10, 10, 10],
    'tall bracket 12x16x37 mm': [12, 16, 37],
    'thin plate 100x100x3 mm': [100, 100, 3],
    'long rod 5x5x300 mm': [5, 5, 300],
    'tiny 0.5 mm speck': [0.5, 0.5, 0.5],
  };

  for (const [name, size] of Object.entries(shapes)) {
    it(`keeps the whole part inside the frame: ${name}`, () => {
      const f = frameThumbnail(size, FOV, ASPECT);
      expect(sphereFitsFrustum(scaledRadius(size, f.scale), f.cameraPosition, FOV, ASPECT)).toBe(true);
    });
  }

  it('reproduces the old bug: longest-side scaling at the old fixed camera crops a cube', () => {
    // Old code: scale = 1.85 / maxDim, camera at (1.8, 1.2, 1.8).
    const size: [number, number, number] = [10, 10, 10];
    const oldScale = 1.85 / 10;
    expect(sphereFitsFrustum(scaledRadius(size, oldScale), [1.8, 1.2, 1.8], FOV, ASPECT)).toBe(false);
  });

  it('keeps the same 3/4 view direction as before', () => {
    const [x, y, z] = frameThumbnail([10, 10, 10], FOV, ASPECT).cameraPosition;
    expect(x).toBeCloseTo(z, 9);
    expect(y / x).toBeCloseTo(1.2 / 1.8, 9);
  });

  it('does not fill the frame edge to edge (leaves a margin)', () => {
    const size: [number, number, number] = [10, 10, 10];
    const f = frameThumbnail(size, FOV, ASPECT, 1.08);
    // With the margin, a 5% larger sphere must still fit.
    expect(sphereFitsFrustum(scaledRadius(size, f.scale) * 1.05, f.cameraPosition, FOV, ASPECT)).toBe(true);
  });

  it('handles a degenerate zero-size geometry without NaN', () => {
    const f = frameThumbnail([0, 0, 0], FOV, ASPECT);
    expect(Number.isFinite(f.scale)).toBe(true);
    expect(f.cameraPosition.every(Number.isFinite)).toBe(true);
  });
});
