import { describe, it, expect } from 'vitest';
import { formatDate, formatDateTime } from '../formatDate';

describe('formatDate', () => {
  it('reads as day, short month, year', () => {
    expect(formatDate(new Date(2026, 11, 12, 10, 0))).toMatch(/^12 Dec 2026$/);
  });
  it('adds the time for formatDateTime', () => {
    expect(formatDateTime(new Date(2026, 11, 12, 15, 5))).toMatch(/^12 Dec 2026, \d{1,2}:05\s?(am|pm)$/i);
  });
});
