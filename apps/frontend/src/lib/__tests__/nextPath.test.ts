import { describe, expect, it } from 'vitest';
import { loginThenReturnTo, safeNextPath } from '../nextPath';

describe('safeNextPath: login only ever returns to a page on this site', () => {
  it('keeps a path on this site, with its query', () => {
    expect(safeNextPath('/checkout?orderId=o1')).toBe('/checkout?orderId=o1');
    expect(safeNextPath('/account')).toBe('/account');
  });

  it('refuses anything that would leave the site', () => {
    for (const raw of ['//evil.example', 'https://evil.example', '/\\evil.example', 'javascript:alert(1)', 'checkout']) {
      expect(safeNextPath(raw)).toBe('/');
    }
  });

  it('falls back when there is nothing to return to', () => {
    expect(safeNextPath(null)).toBe('/');
    expect(safeNextPath('', '/orders')).toBe('/orders');
  });

  it('builds a login link that comes back, encoded', () => {
    expect(loginThenReturnTo('/checkout?orderId=o1')).toBe('/login?next=%2Fcheckout%3ForderId%3Do1');
  });
});
