// Camera framing for ModelThumbnail's offscreen render.
//
// Frames the part by its bounding sphere, not its longest side. The previous
// approach scaled every part so its longest side was 1.85 units and put the
// camera at a fixed spot ~2.81 units away: fine for a long thin part, but a
// chunky one (a cube, a block, a thick plate) reaches up to sqrt(3)/2 of its
// side from the centre, which overflowed the 45° frame -- a 10 mm cube
// rendered as a huge cropped trapezoid running off the top of the card and
// under its checkbox and remove button (reproduced 2026-09-24).

export interface ThumbnailFraming {
  /** Uniform scale to apply to the centred geometry. */
  scale: number;
  /** Camera position, looking at the origin. */
  cameraPosition: [number, number, number];
}

/** Same 3/4 view direction the thumbnail has always used. */
const VIEW_DIRECTION: [number, number, number] = [1.8, 1.2, 1.8];

/**
 * @param size   bounding-box size of the centred geometry (x, y, z)
 * @param fovDeg vertical field of view of the PerspectiveCamera
 * @param aspect width / height of the render target
 * @param margin >1 leaves breathing room around the part
 */
export function frameThumbnail(
  size: [number, number, number],
  fovDeg: number,
  aspect: number,
  margin = 1.08,
): ThumbnailFraming {
  const radius = 0.5 * Math.hypot(size[0], size[1], size[2]);
  // Normalise the part to a unit bounding sphere.
  const scale = radius > 0 ? 1 / radius : 1;

  // A sphere of radius 1 fits a frustum when the camera is 1 / sin(half-angle)
  // away along the tighter of the two half-angles.
  const halfV = (fovDeg * Math.PI) / 360;
  const halfH = Math.atan(Math.tan(halfV) * aspect);
  const distance = (margin * 1) / Math.sin(Math.min(halfV, halfH));

  const len = Math.hypot(...VIEW_DIRECTION);
  const cameraPosition = VIEW_DIRECTION.map((c) => (c / len) * distance) as [number, number, number];
  return { scale, cameraPosition };
}

/**
 * True when a sphere of radius `r` at the origin fits inside the frustum of a
 * camera at `position` looking at the origin (used by tests, and cheap enough
 * to assert on).
 */
export function sphereFitsFrustum(r: number, position: [number, number, number], fovDeg: number, aspect: number): boolean {
  const d = Math.hypot(...position);
  if (d <= r) return false;
  const halfV = (fovDeg * Math.PI) / 360;
  const halfH = Math.atan(Math.tan(halfV) * aspect);
  const needed = Math.asin(r / d);
  return needed <= Math.min(halfV, halfH) + 1e-9;
}
