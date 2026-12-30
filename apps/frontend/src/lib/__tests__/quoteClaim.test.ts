import { describe, expect, it } from 'vitest';
import { quoteReturnPath, signInPathFrom } from '../quoteClaim';

describe('returning to the quote after sign-in (Metorite 1567)', () => {
  it('only ever returns to a customer quote page', () => {
    expect(quoteReturnPath('/quote/99999999-9999-9999-9999-999999999999')).toBe(
      '/quote/99999999-9999-9999-9999-999999999999',
    );
    for (const next of [null, '', '/', '/dashboard', '//evil.example.com', 'https://evil.example.com/quote/g1',
      '/quote/g1/../../dashboard', '/quote/g1?claim=abc', '/quote/', '/quotes']) {
      expect(quoteReturnPath(next)).toBeNull();
    }
  });

  it('the header sign-in button carries the quote page, and only that', () => {
    expect(signInPathFrom('/quote/g1')).toBe('/login?next=%2Fquote%2Fg1');
    expect(signInPathFrom('/quote/g1', '/register')).toBe('/register?next=%2Fquote%2Fg1');
    expect(signInPathFrom('/orders')).toBe('/login');
  });
});
