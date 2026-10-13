import { describe, it, expect } from 'vitest';
import { buildProjectDropdownOptions, buildProjectDisplayNames } from '../projectDropdownUtils';
import type { SavedProject } from '@/store/projectStore';

const CREATED = '2026-10-13T06:00:00Z'; // 13 Oct in India

function createMockProject(id: string, name: string, status: SavedProject['status'] = 'configuring', partCount = 1): SavedProject {
  return {
    id,
    name,
    status,
    savedAt: new Date().toISOString(),
    createdAt: CREATED,
    items: Array.from({ length: partCount }, (_, i) => ({
      id: `item-${id}-${i}`,
      fileName: `${id}-part_${i}.stl`,
      quantity: 1,
    })),
  };
}

describe('projectDropdownUtils - buildProjectDropdownOptions (Issue #165)', () => {
  it('dropdown option builder filters ordered items', () => {
    const projects: SavedProject[] = [
      createMockProject('id-1', 'Project 1', 'configuring', 2),
      createMockProject('id-2', 'Project 2', 'ordered', 1),
      createMockProject('id-3', 'Project 3', 'quoted', 3),
    ];

    const options = buildProjectDropdownOptions(projects);

    expect(options).toHaveLength(2);
    expect(options.some((opt) => opt.id === 'id-2')).toBe(false);
    expect(options[0]).toEqual({
      id: 'id-1',
      label: 'id-1-part_0 + 1 part · 13 Oct',
      partCount: 2,
      displayText: 'id-1-part_0 + 1 part · 13 Oct (2 parts)',
      project: projects[0],
    });
    expect(options[1]).toMatchObject({ id: 'id-3', label: 'id-3-part_0 + 2 parts · 13 Oct', partCount: 3 });
  });

  it('ordering one project never renames the others (first, middle or last)', () => {
    const p1 = createMockProject('proj-1', 'Project 1');
    const p2 = createMockProject('proj-2', 'Project 2');
    const p3 = createMockProject('proj-3', 'Project 3');
    const label = (list: SavedProject[]) =>
      Object.fromEntries(buildProjectDropdownOptions(list).map((o) => [o.id, o.label]));

    const before = label([p1, p2, p3]);
    for (const ordered of ['proj-1', 'proj-2', 'proj-3']) {
      const after = label([p1, p2, p3].map((p) => (p.id === ordered ? { ...p, status: 'ordered' as const } : p)));
      expect(Object.keys(after)).toHaveLength(2);
      expect(after[ordered]).toBeUndefined();
      for (const [id, name] of Object.entries(after)) expect(name).toBe(before[id]);
    }
  });

  it('returns an empty list when nothing is left to show', () => {
    expect(buildProjectDropdownOptions([{ ...createMockProject('p1', 'Project 1'), status: 'ordered' }])).toEqual([]);
    expect(buildProjectDropdownOptions([])).toEqual([]);
    expect(buildProjectDropdownOptions(null)).toEqual([]);
    expect(buildProjectDropdownOptions(undefined)).toEqual([]);
  });

  it('uses stable IDs as identity', () => {
    const remaining = buildProjectDropdownOptions([
      { ...createMockProject('stable-uuid-a', 'Project 1'), status: 'ordered' },
      createMockProject('stable-uuid-b', 'Project 2'),
      createMockProject('stable-uuid-c', 'Project 3'),
    ]);
    expect(remaining.map((o) => o.id)).toEqual(['stable-uuid-b', 'stable-uuid-c']);
    expect(remaining[0].label).toBe('stable-uuid-b-part_0 · 13 Oct');
  });

  it('formats singular and plural part counts correctly', () => {
    const options = buildProjectDropdownOptions([
      createMockProject('p1', 'Project 1', 'configuring', 1),
      createMockProject('p2', 'Project 2', 'configuring', 0),
      createMockProject('p3', 'Project 3', 'configuring', 4),
    ]);
    expect(options[0].displayText).toBe('p1-part_0 · 13 Oct (1 part)');
    expect(options[1].displayText).toBe('Untitled project · 13 Oct (0 parts)');
    expect(options[2].displayText).toBe('p3-part_0 + 3 parts · 13 Oct (4 parts)');
  });
});

describe('buildProjectDisplayNames (#313, #314): one name per project, everywhere', () => {
  it('names auto-named projects from their content, ignoring the stored number', () => {
    const names = buildProjectDisplayNames([createMockProject('a', 'Project 6'), createMockProject('b', 'Project 7')]);
    expect(names).toEqual({ a: 'a-part_0 · 13 Oct', b: 'b-part_0 · 13 Oct' });
  });

  it('shows a customer-chosen name as-is', () => {
    const names = buildProjectDisplayNames([createMockProject('a', 'Project 4'), createMockProject('b', 'Marketing Site')]);
    expect(names.b).toBe('Marketing Site');
    expect(names.a).toBe('a-part_0 · 13 Oct');
  });

  it('the dropdown/sidebar label and the Projects page name are the same string', () => {
    const projects = [
      createMockProject('a', 'Project 3', 'ordered'),
      createMockProject('b', 'Project 5'),
      createMockProject('c', 'Bracket v2'),
    ];
    const names = buildProjectDisplayNames(projects);
    for (const opt of buildProjectDropdownOptions(projects)) {
      expect(opt.label).toBe(names[opt.id]);
    }
    // Ordered projects keep the same name too (orders and staff see it).
    expect(names.a).toBe('a-part_0 · 13 Oct');
  });

  it('a rename is visible under the same project in every view, and changes no other name', () => {
    const before = [createMockProject('a', 'Project 6'), createMockProject('b', 'Project 7')];
    const after = [before[0], { ...before[1], name: 'Marketing Site' }];
    expect(buildProjectDisplayNames(after).b).toBe('Marketing Site');
    expect(buildProjectDropdownOptions(after).find((o) => o.id === 'b')?.label).toBe('Marketing Site');
    expect(buildProjectDisplayNames(after).a).toBe(buildProjectDisplayNames(before).a);
  });
});
