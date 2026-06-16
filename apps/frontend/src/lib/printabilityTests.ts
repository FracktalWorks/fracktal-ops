// =============================================================
// PRINTABILITY TEST SUITE
// Pure functions — no side-effects, no React imports.
// Add more tests here as requirements grow.
// =============================================================

export interface TestResult {
  id: string;
  label: string;
  passed: boolean;
  /** What was actually checked — shown live as the test runs */
  checkDetail: string;
  /** Short error shown inline on the card */
  errorMessage?: string;
  /** Longer explanation shown in the help panel */
  helpText?: string;
}

export interface PrintabilityInput {
  materialId: string | null | undefined;
  color: string | null | undefined;
  quantity: number;
  infillPercent: number;
  boundingBox?: [number, number, number];
  volumeMm3?: number;
  isManifold?: boolean;
}

/** Maximum single-axis print dimension (mm) for the standard bed */
const MAX_PRINT_DIM_MM = 300;

// ----------------------------------------------------------------
// Individual test functions
// ----------------------------------------------------------------

function testMaterialSelected(input: PrintabilityInput): TestResult {
  const passed = !!input.materialId && String(input.materialId).trim() !== '';
  return {
    id: 'material_selected',
    label: 'Material selected',
    checkDetail: passed
      ? `Material ID "${input.materialId}" is set`
      : 'No material ID found — field is empty',
    passed,
    errorMessage: passed ? undefined : 'No material chosen — please select a material.',
    helpText:
      'A print material must be selected before we can estimate cost and validate printability. ' +
      'Choose a material from the dropdown above.',
  };
}

function testColorSelected(input: PrintabilityInput): TestResult {
  const passed = !!input.color && String(input.color).trim() !== '';
  return {
    id: 'color_selected',
    label: 'Color selected',
    checkDetail: passed
      ? `Color "${input.color}" is set`
      : 'Color field is empty',
    passed,
    errorMessage: passed ? undefined : 'No color chosen — please pick a color.',
    helpText:
      'A filament color must be selected. Some colors may add a small surcharge ' +
      'due to specialty pigment costs.',
  };
}

function testQuantityValid(input: PrintabilityInput): TestResult {
  const passed = Number.isInteger(input.quantity) && input.quantity >= 1 && input.quantity <= 999;
  return {
    id: 'quantity_valid',
    label: 'Quantity in range',
    checkDetail: `Qty ${input.quantity} — must be 1 to 999`,
    passed,
    errorMessage: passed ? undefined : `Quantity must be between 1 and 999 (got ${input.quantity}).`,
    helpText:
      'For bulk orders above 999 units, please contact our sales team for a custom quote.',
  };
}

function testBoundingBoxFits(input: PrintabilityInput): TestResult {
  if (!input.boundingBox || input.boundingBox.length < 3) {
    return {
      id: 'size_fits_bed',
      label: 'Part fits print bed',
      checkDetail: 'Geometry not yet available — skipping size check',
      passed: true,
    };
  }
  const [x, y, z] = input.boundingBox;
  const maxDim = Math.max(x, y, z);
  const passed = maxDim <= MAX_PRINT_DIM_MM;
  const dimStr = `${x.toFixed(1)} × ${y.toFixed(1)} × ${z.toFixed(1)} mm`;
  return {
    id: 'size_fits_bed',
    label: 'Part fits print bed',
    checkDetail: `${dimStr} — max single axis ≤ ${MAX_PRINT_DIM_MM} mm`,
    passed,
    errorMessage: passed
      ? undefined
      : `Part is too large (${dimStr}). Max single dimension: ${MAX_PRINT_DIM_MM} mm.`,
    helpText:
      `Our standard print bed accepts parts up to ${MAX_PRINT_DIM_MM} mm on any axis. ` +
      'For oversized parts we can split and bond — contact us for details.',
  };
}

function testVolumePositive(input: PrintabilityInput): TestResult {
  const v = input.volumeMm3 ?? 0;
  const passed = v > 0;
  const cm3 = (v / 1000).toFixed(2);
  return {
    id: 'volume_positive',
    label: 'Part has geometry',
    checkDetail: passed ? `Volume = ${cm3} cm³ (> 0)` : 'Volume = 0 — file may be empty',
    passed,
    errorMessage: passed ? undefined : 'Part volume is zero — the file may be empty or corrupt.',
    helpText:
      'The uploaded file appears to have no solid geometry. Please re-export from your CAD tool ' +
      'and ensure the model is a closed, manifold mesh.',
  };
}

function testInfillInRange(input: PrintabilityInput): TestResult {
  const passed = input.infillPercent > 0 && input.infillPercent <= 100;
  return {
    id: 'infill_in_range',
    label: 'Infill percentage valid',
    checkDetail: `Infill ${input.infillPercent}% — must be 1–100%`,
    passed,
    errorMessage: passed
      ? undefined
      : `Infill ${input.infillPercent}% is invalid. Must be strictly greater than 0%.`,
    helpText:
      'Infill at 0% is not supported for printing as it results in a completely hollow object without any structural integrity. ' +
      'Please increase the infill to at least 5% (recommended 15-20% for typical strength).',
  };
}

// ----------------------------------------------------------------
// Placeholder tests wired for future implementation
// ----------------------------------------------------------------

function testWallThickness(_input: PrintabilityInput): TestResult {
  // TODO: implement minimum wall thickness check (≥ 0.8 mm for FDM)
  return {
    id: 'wall_thickness',
    label: 'Wall thickness',
    checkDetail: 'Minimum wall check coming soon',
    passed: true,
  };
}

function testManifoldMesh(input: PrintabilityInput): TestResult {
  // If isManifold is explicitly false, flag it; otherwise pass
  const passed = input.isManifold !== false;
  const detail = input.isManifold === undefined
    ? 'Manifold data not available — skipped'
    : input.isManifold
    ? 'Mesh is watertight (no open edges)'
    : 'Open edges detected in mesh';
  return {
    id: 'manifold_mesh',
    label: 'Mesh is watertight',
    checkDetail: detail,
    passed,
    errorMessage: passed
      ? undefined
      : 'Mesh has open edges — the part may not print correctly.',
    helpText:
      'A watertight (manifold) mesh is required for slicing. ' +
      'Use Meshmixer, Netfabb, or your CAD tool\'s repair feature to fix open edges.',
  };
}

// ----------------------------------------------------------------
// Main entry point
// ----------------------------------------------------------------

/**
 * Run all printability tests for the given part configuration.
 * Returns results in display order.
 */
export function runPrintabilityTests(input: PrintabilityInput): TestResult[] {
  return [
    testMaterialSelected(input),
    testColorSelected(input),
    testQuantityValid(input),
    testBoundingBoxFits(input),
    testVolumePositive(input),
    testInfillInRange(input),
    testManifoldMesh(input),
    testWallThickness(input),
  ];
}

export function allTestsPassed(results: TestResult[]): boolean {
  return results.every((r) => r.passed);
}
