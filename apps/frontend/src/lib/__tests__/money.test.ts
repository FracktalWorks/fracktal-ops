import { describe, it, expect } from 'vitest';
import { toPaise, fromPaise, formatINR } from '../money';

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
});
