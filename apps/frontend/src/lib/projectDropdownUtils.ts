import type { SavedProject } from '@/store/projectStore';
import { projectDisplayName } from '@/lib/projectName';

export interface ProjectDropdownOption {
  /** Stable project UUID — source of truth for identity */
  id: string;
  /** Display name from buildProjectDisplayNames: the customer's own name, or one built from its parts */
  label: string;
  /** Number of items/parts in this project */
  partCount: number;
  /** Formatted display text, e.g. "Bracket + 1 part · 13 Oct (2 parts)" */
  displayText: string;
  /** Full underlying project object */
  project: SavedProject;
}

/**
 * The one name to show for each project, everywhere it appears (sidebar,
 * Projects page, upload dropdown, and the rename box's starting value).
 *
 * Auto names ("Project 7") used to be shown as positions among the visible
 * projects, so ordering one renumbered the rest ("Project 2" became
 * "Project 1"), and staff saw many customers' projects all called
 * "Project 1". Now an auto name is shown from the project's own content
 * ("Bracket + 3 parts · 13 Oct", see lib/projectName.ts -- the backend
 * gives staff the same name); a name the customer typed is shown as-is.
 */
export function buildProjectDisplayNames(
  projects: SavedProject[] | undefined | null
): Record<string, string> {
  const names: Record<string, string> = {};
  for (const proj of projects ?? []) {
    if (!proj) continue;
    names[proj.id] = projectDisplayName(
      proj.name,
      (proj.items || []).map((i) => i.fileName),
      proj.createdAt || proj.savedAt,
    );
  }
  return names;
}

/**
 * Builds sequential, gap-free dropdown options for projects.
 *
 * Rules:
 * - Filters out ordered items (`project.status === 'ordered'`).
 * - Uses stable project `id` for identity (not array index).
 * - Labels come from buildProjectDisplayNames (content-based, never renumbered).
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
