import { describe, it, expect } from 'vitest';
import { toPaise, fromPaise, formatINR, normalizeNumericInput, formatCurrencyInput } from '../money';

describe('money.ts utilities', () => {
  it('converts rupees to paise correctly', () => {
    expect(toPaise(null)).toBeNull();
    expect(toPaise(undefined)).toBeNull();
    expect(toPaise(0)).toBe(0);
    expect(toPaise(100)).toBe(10000);
    expect(toPaise(259.69)).toBe(25969);
  });

  it('converts paise to rupees correctly', () => {
    expect(fromPaise(null)).toBeNull();
    expect(fromPaise(undefined)).toBeNull();
    expect(fromPaise(0)).toBe(0);
    expect(fromPaise(25969)).toBe(259.69);
  });

  it('formats INR strings correctly', () => {
    expect(formatINR(null)).toBe('₹0.00');
    expect(formatINR(0)).toBe('₹0.00');
    expect(formatINR(25969)).toBe('₹259.69');
    expect(formatINR(259.69, false)).toBe('₹259.69');
    expect(formatINR(25969, true, false)).toBe('259.69');
  });

  it('normalizes numeric inputs by stripping Float32/Float64 noise while preserving meaningful precision (#621)', () => {
    expect(normalizeNumericInput(0)).toBe('0');
    expect(normalizeNumericInput(-0)).toBe('0');
    expect(normalizeNumericInput(42)).toBe('42');
    expect(normalizeNumericInput(0.75)).toBe('0.75');
    expect(normalizeNumericInput(1.2400000095367432)).toBe('1.24');
    expect(normalizeNumericInput(0.6000000238418579)).toBe('0.6');
    expect(normalizeNumericInput(0.4000000059604645)).toBe('0.4');
    expect(normalizeNumericInput(0.1 + 0.2)).toBe('0.3');
    expect(normalizeNumericInput(1.23456789)).toBe('1.23456789');
    expect(normalizeNumericInput(Number.NaN)).toBe('');
    expect(normalizeNumericInput(Number.POSITIVE_INFINITY, { fallback: '0' })).toBe('0');
    expect(normalizeNumericInput(null)).toBe('');
    expect(normalizeNumericInput(undefined)).toBe('');
  });

  it('formats currency inputs to exactly two decimal places (#621)', () => {
    expect(formatCurrencyInput(327.8800048828125)).toBe('327.88');
    expect(formatCurrencyInput(120000)).toBe('120000.00');
    expect(formatCurrencyInput(0)).toBe('0.00');
    expect(formatCurrencyInput(Number.NaN)).toBe('0.00');
  });
});
