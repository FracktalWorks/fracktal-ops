import { describe, it, expect } from 'vitest';
import { materialColors, tidyColors } from '../materialColors';

const STANDARD = ['White', 'Black', 'Red'];

describe('materialColors', () => {
  it("offers the material's own colours when staff have set them", () => {
    // Production's ULTEM-1010 on 2026-10-23.
    expect(materialColors({ colors: ['white', 'Black', 'Grey'] }, STANDARD)).toEqual(['White', 'Black', 'Grey']);
  });

  it('falls back to the standard list when none are set', () => {
    expect(materialColors({ colors: [] }, STANDARD)).toBe(STANDARD);
    expect(materialColors({ colors: null }, STANDARD)).toBe(STANDARD);
    expect(materialColors(undefined, STANDARD)).toBe(STANDARD);
  });
});

describe('tidyColors', () => {
  it('trims, capitalises and drops blanks and repeats', () => {
    expect(tidyColors([' white ', 'White', 'WHITE', '', '  ', 'natural  grey'])).toEqual(['White', 'Natural grey']);
  });
});
