import { describe, it, expect } from 'vitest';
import { projectDisplayName, isAutoProjectName } from '../projectName';
import { groupQuoteLines, type QuoteLine } from '../quoteRows';

// Mirrors apps/backend/test_project_names.py -- same rule on both sides.
const CREATED = '2026-10-13T06:00:00Z'; // 13 Oct in India

describe('projectDisplayName', () => {
  it('builds auto names from the parts and the day', () => {
    expect(projectDisplayName('Project 7', ['gear.stl', 'Bracket.STL', 'clip.stl', 'arm.3mf'], CREATED)).toBe('arm + 3 parts · 13 Oct');
    expect(projectDisplayName('Project 1', ['Bracket.stl', 'clip.stl'], CREATED)).toBe('Bracket + 1 part · 13 Oct');
    expect(projectDisplayName('', ['Bracket.stl'], CREATED)).toBe('Bracket · 13 Oct');
    expect(projectDisplayName('Project', [], CREATED)).toBe('Untitled project · 13 Oct');
  });

  it('keeps a name the customer typed', () => {
    expect(projectDisplayName('  Drone frame v2 ', ['a.stl'], CREATED)).toBe('Drone frame v2');
    expect(isAutoProjectName('Project Alpha')).toBe(false);
    expect(isAutoProjectName('project 12')).toBe(true);
  });

  it('never renumbers: the name depends only on the project itself', () => {
    expect(projectDisplayName('Project 2', ['clip.stl'], CREATED)).toBe(projectDisplayName('Project 1', ['clip.stl'], CREATED));
  });

  it('reads old hash file names as "Part" and uses the India day', () => {
    expect(projectDisplayName('Project 1', [`06c56dc2${'0'.repeat(56)}.stl`], CREATED)).toBe('Part · 13 Oct');
    expect(projectDisplayName('Project 1', ['a.stl'], '2026-10-12T20:00:00Z')).toBe('a · 13 Oct');
  });
});

function line(over: Partial<QuoteLine> & { id: string }): QuoteLine {
  return {
    customer: { name: 'Asha' }, order: null, project: null, calculatedPrice: 100, quantity: 1,
    createdAt: '2026-10-13T06:00:00Z', material: { name: 'PLA' }, status: 'draft', ...over,
  };
}

describe('groupQuoteLines (staff Quotes list)', () => {
  it('shows one row per project, with its parts, total and status', () => {
    const project = { id: 'p1', name: 'Project 1', displayName: 'Bracket + 1 part · 13 Oct' };
    const rows = groupQuoteLines([
      line({ id: 'a', project, fileName: 'Bracket.stl', calculatedPrice: 100, quantity: 2 }),
      line({ id: 'b', project, fileName: 'clip.stl', calculatedPrice: 50, createdAt: '2026-10-13T07:00:00Z' }),
      line({ id: 'c', fileName: 'solo.stl' }),
    ]);
    expect(rows).toHaveLength(2);
    const p = rows.find((r) => r.kind === 'project')!;
    expect(p.title).toBe('Bracket + 1 part · 13 Oct');
    expect(p.lines.map((l) => l.id)).toEqual(['a', 'b']);
    expect(p.total).toBe(250);
    expect(p.status).toBe('draft');
    expect(p.href).toBe('/dashboard/quote/a'); // no staff Projects page (#379)
    expect(rows[0]).toBe(p); // most recent activity first
  });

  it('groups by order, then staff quote group; summarises mixed statuses', () => {
    const order = { id: 'o1', orderNumber: 'FW-1' };
    const rows = groupQuoteLines([
      line({ id: 'a', order, status: 'sent' }),
      line({ id: 'b', order, status: 'sent' }),
      line({ id: 'c', order, status: 'draft' }),
      line({ id: 'd', quoteGroupId: 'g1', fileName: 'x.stl' }),
      line({ id: 'e', quoteGroupId: 'g1', fileName: 'y.stl' }),
    ]);
    const o = rows.find((r) => r.kind === 'order')!;
    expect(o.title).toBe('Order FW-1');
    expect(o.mixedStatus).toBe(true);
    expect(o.status).toBe('2 sent · 1 draft');
    const q = rows.find((r) => r.kind === 'quote')!;
    expect(q.title).toBe('x.stl + 1 more');
  });
});
