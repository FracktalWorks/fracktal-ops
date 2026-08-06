/**
 * C1 DFM Orientation Mode Configuration
 * 'auto'   = Mode A: Automatically apply recommended orientation on DFM analysis completion
 * 'manual' = Mode B: Require explicit user opt-in ("Apply Recommended Orientation")
 *
 * Configured via single export so product decision can flip without code redesign.
 */
export const DEFAULT_ORIENTATION_MODE: 'auto' | 'manual' = 'manual';

export interface BestOrientation {
  rotation_x_deg: number;
  rotation_y_deg: number;
  rotation_z_deg: number;
}

export interface AutoOrientSource {
  best_orientation?: BestOrientation;
  improvement_percent?: number;
}

/**
 * Safely parses and validates DFM orientation recommendations.
 * Rejects invalid, non-numeric, infinite, or all-zero rotations.
 */
export function resolveRecommendedOrientation(bestOrientSource: AutoOrientSource | null | undefined): [number, number, number] | null {
  if (!bestOrientSource?.best_orientation) return null;
  const { rotation_x_deg, rotation_y_deg, rotation_z_deg } = bestOrientSource.best_orientation;
  if (
    typeof rotation_x_deg !== 'number' || isNaN(rotation_x_deg) || !isFinite(rotation_x_deg) ||
    typeof rotation_y_deg !== 'number' || isNaN(rotation_y_deg) || !isFinite(rotation_y_deg) ||
    typeof rotation_z_deg !== 'number' || isNaN(rotation_z_deg) || !isFinite(rotation_z_deg)
  ) {
    return null;
  }
  if (rotation_x_deg === 0 && rotation_y_deg === 0 && rotation_z_deg === 0) return null;
  return [rotation_x_deg, rotation_y_deg, rotation_z_deg];
}

/**
 * Computes initial applied orientation state based on mode A (auto-apply) vs mode B (manual).
 */
export function determineInitialAppliedOrientation(
  recommended: [number, number, number] | null,
  mode: 'auto' | 'manual'
): [number, number, number] | null {
  if (mode === 'auto') {
    return recommended;
  }
  return null;
}
