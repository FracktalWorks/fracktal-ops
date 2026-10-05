import { describe, it, expect } from 'vitest';
import { buildProjectDropdownOptions, buildProjectDisplayNames } from '../projectDropdownUtils';
import type { SavedProject } from '@/store/projectStore';

function createMockProject(id: string, name: string, status: SavedProject['status'] = 'configuring', partCount = 1): SavedProject {
  return {
    id,
    name,
    status,
    savedAt: new Date().toISOString(),
    items: Array.from({ length: partCount }, (_, i) => ({
      id: `item-${id}-${i}`,
      fileName: `part_${i}.stl`,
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
      label: 'Project 1',
      partCount: 2,
      displayText: 'Project 1 (2 parts)',
      project: projects[0],
    });
    expect(options[1]).toEqual({
      id: 'id-3',
      label: 'Project 2',
      partCount: 3,
      displayText: 'Project 2 (3 parts)',
      project: projects[2],
    });
  });

  it('relabeling works after removing first item', () => {
    // Initial 3 projects
    const p1 = createMockProject('proj-1', 'Project 1', 'configuring');
    const p2 = createMockProject('proj-2', 'Project 2', 'configuring');
    const p3 = createMockProject('proj-3', 'Project 3', 'configuring');

    const initial = buildProjectDropdownOptions([p1, p2, p3]);
    expect(initial.map((o) => ({ id: o.id, label: o.label }))).toEqual([
      { id: 'proj-1', label: 'Project 1' },
      { id: 'proj-2', label: 'Project 2' },
      { id: 'proj-3', label: 'Project 3' },
    ]);

    // First item ordered: p1 becomes ordered
    const afterFirstOrdered = [
      { ...p1, status: 'ordered' as const },
      p2,
      p3,
    ];

    const updated = buildProjectDropdownOptions(afterFirstOrdered);
    expect(updated).toHaveLength(2);
    // Old Project 2 -> new Project 1, old Project 3 -> new Project 2
    expect(updated[0]).toMatchObject({
      id: 'proj-2',
      label: 'Project 1',
    });
    expect(updated[1]).toMatchObject({
      id: 'proj-3',
      label: 'Project 2',
    });
  });

  it('relabeling works after removing middle item', () => {
    const p1 = createMockProject('proj-1', 'Project 1', 'configuring');
    const p2 = createMockProject('proj-2', 'Project 2', 'configuring');
    const p3 = createMockProject('proj-3', 'Project 3', 'configuring');

    // Middle item ordered: p2 becomes ordered
    const afterMiddleOrdered = [
      p1,
      { ...p2, status: 'ordered' as const },
      p3,
    ];

    const updated = buildProjectDropdownOptions(afterMiddleOrdered);
    expect(updated).toHaveLength(2);
    expect(updated[0]).toMatchObject({
      id: 'proj-1',
      label: 'Project 1',
    });
    expect(updated[1]).toMatchObject({
      id: 'proj-3',
      label: 'Project 2',
    });
  });

  it('relabeling works after removing last/only item', () => {
    const p1 = createMockProject('proj-1', 'Project 1', 'configuring');
    const p2 = createMockProject('proj-2', 'Project 2', 'configuring');
    const p3 = createMockProject('proj-3', 'Project 3', 'configuring');

    // Removing last item: p3 becomes ordered
    const afterLastOrdered = [
      p1,
      p2,
      { ...p3, status: 'ordered' as const },
    ];

    const updated = buildProjectDropdownOptions(afterLastOrdered);
    expect(updated).toHaveLength(2);
    expect(updated[0]).toMatchObject({
      id: 'proj-1',
      label: 'Project 1',
    });
    expect(updated[1]).toMatchObject({
      id: 'proj-2',
      label: 'Project 2',
    });

    // Single item project list: p1 ordered -> returns empty list
    const singleProjectList = [{ ...p1, status: 'ordered' as const }];
    expect(buildProjectDropdownOptions(singleProjectList)).toEqual([]);

    // Edge cases: null/undefined/empty array
    expect(buildProjectDropdownOptions([])).toEqual([]);
    expect(buildProjectDropdownOptions(null)).toEqual([]);
    expect(buildProjectDropdownOptions(undefined)).toEqual([]);
  });

  it('preserves stable IDs as identity while updating display labels', () => {
    const pA = createMockProject('stable-uuid-a', 'Project 1');
    const pB = createMockProject('stable-uuid-b', 'Project 2');
    const pC = createMockProject('stable-uuid-c', 'Project 3');

    // Ordering A
    const remaining = buildProjectDropdownOptions([
      { ...pA, status: 'ordered' },
      pB,
      pC,
    ]);

    // Option 0 must have stable UUID for B, but label "Project 1"
    expect(remaining[0].id).toBe('stable-uuid-b');
    expect(remaining[0].label).toBe('Project 1');

    // Option 1 must have stable UUID for C, but label "Project 2"
    expect(remaining[1].id).toBe('stable-uuid-c');
    expect(remaining[1].label).toBe('Project 2');
  });

  it('formats singular and plural part counts correctly', () => {
    const p1 = createMockProject('p1', 'Project 1', 'configuring', 1);
    const p2 = createMockProject('p2', 'Project 2', 'configuring', 0);
    const p3 = createMockProject('p3', 'Project 3', 'configuring', 4);

    const options = buildProjectDropdownOptions([p1, p2, p3]);
    expect(options[0].displayText).toBe('Project 1 (1 part)');
    expect(options[1].displayText).toBe('Project 2 (0 parts)');
    expect(options[2].displayText).toBe('Project 3 (4 parts)');
  });
});

describe('buildProjectDisplayNames (#313, #314): one name per project, everywhere', () => {
  it('shows gap-free positions for auto-generated names, not the stored number', () => {
    // Stored numbers have gaps after deletions ("Project 6", "Project 7").
    const names = buildProjectDisplayNames([
      createMockProject('a', 'Project 6'),
      createMockProject('b', 'Project 7'),
    ]);
    expect(names).toEqual({ a: 'Project 1', b: 'Project 2' });
  });

  it('shows a customer-chosen name as-is, and it does not shift the numbering of others', () => {
    const names = buildProjectDisplayNames([
      createMockProject('a', 'Project 4'),
      createMockProject('b', 'Marketing Site'),
      createMockProject('c', 'Project 9'),
    ]);
    expect(names).toEqual({ a: 'Project 1', b: 'Marketing Site', c: 'Project 3' });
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
    // Ordered projects are not in the sidebar; they keep their stored name.
    expect(names.a).toBe('Project 3');
  });

  it('a rename is visible under the same project in every view', () => {
    const before = [createMockProject('a', 'Project 6'), createMockProject('b', 'Project 7')];
    const after = [before[0], { ...before[1], name: 'Marketing Site' }];
    expect(buildProjectDisplayNames(after).b).toBe('Marketing Site');
    expect(buildProjectDropdownOptions(after).find((o) => o.id === 'b')?.label).toBe('Marketing Site');
    // ...and the other project's label doesn't change because of it.
    expect(buildProjectDisplayNames(after).a).toBe('Project 1');
  });
});
