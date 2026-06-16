import { create } from 'zustand';
import { persist } from 'zustand/middleware';

// =============================================================
// PROJECT STORE
// Saves a lightweight snapshot each time "Calculate" is clicked.
// Projects are auto-named "Project 1", "Project 2", etc.
// =============================================================

export interface SavedProject {
  /** Unique project ID */
  id: string;
  /** Auto-generated name, e.g. "Project 1" */
  name: string;
  /** The job item ID that this project maps to */
  jobItemId: string;
  /** Human-readable filename for display */
  fileName: string;
  /** Material name at time of save */
  materialName: string;
  /** Color at time of save */
  color: string;
  /** Quantity at time of save */
  quantity: number;
  /** Infill % at time of save */
  infillPercent: number;
  /** ISO timestamp */
  savedAt: string;
  /** Whether all tests passed */
  allPassed: boolean;
}

interface ProjectState {
  projects: SavedProject[];
  /** Counter used for auto-naming */
  nextIndex: number;
}

interface ProjectActions {
  /**
   * Save or update a project snapshot.
   * If a project with the same jobItemId exists, it is updated in place.
   * Otherwise a new "Project N" is created.
   */
  saveProject: (input: Omit<SavedProject, 'id' | 'name' | 'savedAt'>) => void;
  removeProject: (id: string) => void;
  clearProjects: () => void;
}

export const useProjectStore = create<ProjectState & ProjectActions>()(
  persist(
    (set, get) => ({
      projects: [],
      nextIndex: 1,

      saveProject: (input) => {
        const { projects, nextIndex } = get();
        const existing = projects.find((p) => p.jobItemId === input.jobItemId);

        if (existing) {
          // Update existing project in place (keep original name)
          set({
            projects: projects.map((p) =>
              p.jobItemId === input.jobItemId
                ? {
                    ...p,
                    ...input,
                    savedAt: new Date().toISOString(),
                  }
                : p
            ),
          });
        } else {
          // Create a new project with the next sequential name
          const newProject: SavedProject = {
            ...input,
            id: crypto.randomUUID(),
            name: `Project ${nextIndex}`,
            savedAt: new Date().toISOString(),
          };
          set({
            projects: [...projects, newProject],
            nextIndex: nextIndex + 1,
          });
        }
      },

      removeProject: (id) => {
        set((state) => ({
          projects: state.projects.filter((p) => p.id !== id),
        }));
      },

      clearProjects: () => {
        set({ projects: [], nextIndex: 1 });
      },
    }),
    {
      name: 'fracktal-projects',
      version: 1,
    }
  )
);
