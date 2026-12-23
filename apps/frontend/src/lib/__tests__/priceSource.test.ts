import { describe, it, expect } from 'vitest';
import { priceSourceFor } from '../priceSource';

describe('quote line price source (#604)', () => {
  it('a typed ₹0 is a manual price, so the server drops the engine snapshot', () => {
    expect(priceSourceFor(0)).toBe('manual');
  });
  it('any typed price is manual', () => {
    expect(priceSourceFor(1250)).toBe('manual');
  });
  it('no override means the slice price', () => {
    expect(priceSourceFor(null)).toBe('slice');
    expect(priceSourceFor(undefined)).toBe('slice');
  });
});
