// Types + constants split out of ModelViewer.tsx so callers that only need
// them (not the actual <ModelViewer> component) don't pull three.js/
// @react-three/fiber/@react-three/drei into their bundle. ModelViewer.tsx
// itself is lazy-loaded by every real consumer (InlinePartCard/CheckoutPage/
// DfmCheckPage) since it's genuinely three.js-heavy and used deep inside the
// public, unauthenticated customer flow -- but DfmCheckPage.tsx also needs
// MARKER_KIND_COLORS/MARKER_KIND_LABELS as plain values outside the lazy
// boundary (module-level helper functions, a legend rendered before any
// model has loaded). A static import of a value re-exported from
// ModelViewer.tsx would force bundlers to evaluate that whole module (and
// its three.js imports) eagerly regardless of the lazy() call elsewhere --
// this file has zero runtime dependencies, so importing from it never does
// that.

/** A marker to plot on the model, e.g. a DFM check's problem location. */
export interface ModelMarker {
  /** Raw mm coordinates — same frame as the original loaded STL geometry (pre-scale, pre-center). */
  position: [number, number, number];
  color?: string;
  kind?: 'thin-wall' | 'overhang' | 'cavity' | 'hole' | 'degenerate-face' | 'narrow-opening' | 'sharp-corner' | 'bridge' | 'trapped-overhang' | 'warping-risk';
  label?: string;
  radius?: number;
}

// Every kind gets its own color and plain-English name — 'hole' and
// 'degenerate-face' used to share a color with 'thin-wall' (all mapped to the
// same red), so a Mesh Integrity marker and a Wall Thickness marker were
// visually indistinguishable. Exported so callers can render a legend instead
// of expecting the color to be self-explanatory on its own.
export const MARKER_KIND_COLORS: Record<NonNullable<ModelMarker['kind']>, string> = {
  'thin-wall': '#ef4444',
  overhang: '#f59e0b',
  cavity: '#a855f7',
  hole: '#dc2626',
  'degenerate-face': '#ec4899',
  'narrow-opening': '#0ea5e9',
  'sharp-corner': '#84cc16',
  bridge: '#f472b6',
  'trapped-overhang': '#b91c1c',
  'warping-risk': '#fbbf24',
};
export const MARKER_KIND_LABELS: Record<NonNullable<ModelMarker['kind']>, string> = {
  'thin-wall': 'Thin wall',
  overhang: 'Overhang',
  cavity: 'Trapped cavity',
  hole: 'Hole',
  'degenerate-face': 'Degenerate face',
  'narrow-opening': 'Narrow opening',
  'sharp-corner': 'Sharp corner',
  bridge: 'Bridge span',
  'trapped-overhang': 'Trapped overhang',
  'warping-risk': 'Warping risk',
};

/** The real affected triangles for the currently-selected check, painted
 * directly onto the model surface via per-vertex colors -- distinct from
 * ModelMarker's point dots, which mark a location near a defect but don't
 * show its true extent/shape. faceIndices are indices into the ORIGINAL
 * (pre-scale, pre-center) mesh's face array, same frame as ModelMarker's
 * raw mm coordinates. */
export interface FaceHighlight {
  faceIndices: number[];
  color: string;
}
