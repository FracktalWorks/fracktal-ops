import { describe, it } from 'vitest';
import {
  DEFAULT_ORIENTATION_MODE,
  resolveRecommendedOrientation,
  determineInitialAppliedOrientation,
} from '@/lib/orientationUtils';

// ── C1 Unit Tests ─────────────────────────────────────────────────────────────

function assertEqual(actual: any, expected: any, message: string) {
  const actualStr = JSON.stringify(actual);
  const expectedStr = JSON.stringify(expected);
  if (actualStr !== expectedStr) {
    throw new Error(`TEST FAILED: ${message} | Expected: ${expectedStr}, Got: ${actualStr}`);
  }
}

export function runC1OrientationTests() {
  console.log('Running C1 DFM Orientation UX Unit Tests...');

  // Test 1: Configured default orientation mode
  assertEqual(DEFAULT_ORIENTATION_MODE, 'manual', 'DEFAULT_ORIENTATION_MODE defaults to manual (Mode B)');

  // Test 2: Valid recommendation parsing
  const validDfm = {
    best_orientation: { rotation_x_deg: 90, rotation_y_deg: 0, rotation_z_deg: 45 },
    improvement_percent: 18,
  };
  assertEqual(
    resolveRecommendedOrientation(validDfm),
    [90, 0, 45],
    'Valid rotation angles resolve to [90, 0, 45]'
  );

  // Test 3: Zero-degree recommendation handling
  const zeroDfm = {
    best_orientation: { rotation_x_deg: 0, rotation_y_deg: 0, rotation_z_deg: 0 },
    improvement_percent: 0,
  };
  assertEqual(
    resolveRecommendedOrientation(zeroDfm),
    null,
    'All-zero rotation resolves to null (no rotation needed)'
  );

  // Test 4: Missing or partial recommendation handling
  assertEqual(resolveRecommendedOrientation(null), null, 'Null DFM source resolves to null safely');
  assertEqual(resolveRecommendedOrientation({}), null, 'Missing best_orientation resolves to null safely');
  assertEqual(
    resolveRecommendedOrientation({ best_orientation: { rotation_x_deg: NaN, rotation_y_deg: 0, rotation_z_deg: 0 } as any }),
    null,
    'NaN rotation angle resolves to null safely without crash'
  );

  // Test 5: Mode A (Auto-apply) vs Mode B (Manual Opt-In) initial state
  const recommended: [number, number, number] = [90, 0, 0];
  assertEqual(
    determineInitialAppliedOrientation(recommended, 'auto'),
    [90, 0, 0],
    'Mode A (Auto) automatically applies recommended orientation'
  );
  assertEqual(
    determineInitialAppliedOrientation(recommended, 'manual'),
    null,
    'Mode B (Manual) leaves initial applied orientation as null until explicit user action'
  );

  console.log('✅ ALL C1 DFM ORIENTATION TESTS PASSED 100%!');
}

describe('C1 DFM Orientation (extracted test)', () => {
  it('runs the C1 orientation assertions', () => {
    runC1OrientationTests();
  });
});


