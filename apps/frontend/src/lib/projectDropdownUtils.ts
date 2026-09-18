import type { SavedProject } from '@/store/projectStore';

export interface ProjectDropdownOption {
  /** Stable project UUID — source of truth for identity */
  id: string;
  /** Sequentially derived display label, e.g. "Project 1", "Project 2" */
  label: string;
  /** Number of items/parts in this project */
  partCount: number;
  /** Formatted display text, e.g. "Project 1 (2 parts)" */
  displayText: string;
  /** Full underlying project object */
  project: SavedProject;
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

  return projects
    .filter((proj): proj is SavedProject => Boolean(proj && proj.status !== 'ordered'))
    .map((proj, index) => {
      const label = `Project ${index + 1}`;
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
