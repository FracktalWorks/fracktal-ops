import { describe, it, expect } from 'vitest';
import { checkReason } from '../InlinePartCard';

describe('checkReason: printability notes in plain words', () => {
  it('uses the check message when the server sends one', () => {
    expect(checkReason({ check: 'thin_wall', message: 'Walls under 0.8 mm' })).toBe('Walls under 0.8 mm');
  });

  it('explains a known check without its raw key', () => {
    const text = checkReason({ check: 'thin_wall' });
    expect(text).toBe('Walls thinner than this material can print reliably');
    expect(text).not.toContain('thin_wall');
  });

  it('never shows an unknown raw key', () => {
    expect(checkReason({ check: 'new_rule_x' })).toBe('Flagged by a printability check');
  });
});
