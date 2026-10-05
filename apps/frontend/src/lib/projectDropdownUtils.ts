import type { SavedProject } from '@/store/projectStore';

export interface ProjectDropdownOption {
  /** Stable project UUID — source of truth for identity */
  id: string;
  /** Display name from buildProjectDisplayNames: the customer's own name, or "Project <position>" */
  label: string;
  /** Number of items/parts in this project */
  partCount: number;
  /** Formatted display text, e.g. "Project 1 (2 parts)" */
  displayText: string;
  /** Full underlying project object */
  project: SavedProject;
}

const DEFAULT_PROJECT_NAME = /^Project \d+$/i;

/**
 * The one name to show for each project, everywhere it appears (sidebar,
 * Projects page, upload dropdown, and the rename box's starting value).
 *
 * New projects are created as "Project <n>" with n frozen at creation, so
 * after deletions/orders the stored numbers have gaps ("Project 7"). Those
 * auto-generated names are shown as gap-free positions among the visible
 * (not-ordered) projects instead; a name the customer typed is shown as-is.
 * The sidebar used to renumber while the Projects page showed the stored
 * name, so the same project could be "Project 1" in one and "Project 7" in
 * the other -- renaming "Project 1" on one screen visibly changed a
 * different "Project 1" on the other (#313, #314).
 */
export function buildProjectDisplayNames(
  projects: SavedProject[] | undefined | null
): Record<string, string> {
  const names: Record<string, string> = {};
  let position = 0;
  for (const proj of projects ?? []) {
    if (!proj) continue;
    const visible = proj.status !== 'ordered';
    if (visible) position += 1;
    const stored = (proj.name || '').trim();
    names[proj.id] =
      visible && (!stored || DEFAULT_PROJECT_NAME.test(stored)) ? `Project ${position}` : stored || 'Project';
  }
  return names;
}

/**
 * Builds sequential, gap-free dropdown options for projects.
 *
 * Rules:
 * - Filters out ordered items (`project.status === 'ordered'`).
 * - Uses stable project `id` for identity (not array index).
 * - Dynamically derives display label from visible list (`Project ${index + 1}`).
 * - Ensures zero-gap re-sequencing after any item removal (first, middle, or last).
 * - Returns an empty array `[]` when input is empty or all projects are ordered.
 */
export function buildProjectDropdownOptions(
  projects: SavedProject[] | undefined | null
): ProjectDropdownOption[] {
  if (!projects || !Array.isArray(projects)) {
    return [];
  }

  const displayNames = buildProjectDisplayNames(projects);
  return projects
    .filter((proj): proj is SavedProject => Boolean(proj && proj.status !== 'ordered'))
    .map((proj) => {
      const label = displayNames[proj.id];
      const partCount = proj.items?.length || 0;
      const partSuffix = partCount === 1 ? 'part' : 'parts';
      const displayText = `${label} (${partCount} ${partSuffix})`;

      return {
        id: proj.id,
        label,
        partCount,
        displayText,
        project: proj,
      };
    });
}
