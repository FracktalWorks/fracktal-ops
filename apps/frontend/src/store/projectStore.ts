import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import axios from 'axios';

const API_BASE_URL = (import.meta as any).env?.VITE_API_URL || '';

// =============================================================
// PROJECT STORE
// Projects are saved sessions — each part card that has been
// calculated becomes a project. Projects can be sent to the
// internal team via "Get Help" or placed as an order.
// =============================================================

export type ProjectStatus = 'needs_help' | 'in_review' | 'quoted' | 'ordered';

export interface SavedProjectItem {
  id?: string;
  fileName: string;
  fileUrl?: string;
  materialName?: string;
  processName?: string;
  applicationCategory?: string;
  subApplication?: string;
  color?: string;
  infillPercent?: number;
  quantity: number;
  unitPrice?: number;
  totalPrice?: number;
}

export interface SavedProject {
  id: string;
  /** Auto-generated random name, e.g. "Project Kestrel" */
  name: string;
  /** Optional — set when user provides email */
  customerEmail?: string;
  status: ProjectStatus;
  
  items: SavedProjectItem[];
  
  totalPrice?: number;
  notes?: string;
  /** ISO timestamp of last save */
  savedAt: string;
  /** Backend ID once synced (may differ from local id) */
  backendId?: string;
}

interface ProjectState {
  projects: SavedProject[];
  /** The project ID tied to the current upload session (cleared on new session) */
  activeSessionProjectId: string | null;
}

interface ProjectActions {
  /**
   * Add a brand-new project to the store and optionally sync to backend.
   * Returns the created project's local ID.
   */
  addProject: (input: Omit<SavedProject, 'id' | 'name' | 'savedAt'>) => string;
  /**
   * Update an existing project in-store and optionally sync to backend.
   */
  updateProject: (id: string, updates: Partial<Omit<SavedProject, 'id'>>) => void;
  removeProject: (id: string) => void;
  clearProjects: () => void;
  setActiveSessionProject: (id: string | null) => void;
  /** POST to backend — called when user clicks Get Help */
  syncToBackend: (id: string) => Promise<void>;
  /** PATCH to backend — update status etc. */
  patchBackend: (id: string, updates: Record<string, unknown>) => Promise<void>;
  /** DELETE on backend */
  deleteFromBackend: (id: string) => Promise<void>;

  // Legacy compat — kept so existing callers still compile (updated for items array)
  saveProject: (input: {
    jobItemId: string;
    fileName: string;
    materialName: string;
    color: string;
    quantity: number;
    infillPercent: number;
    allPassed: boolean;
  }) => void;
}

// ─── Adjective + bird name generator for random project names ────
const ADJECTIVES = ['Swift', 'Kestrel', 'Arctic', 'Cobalt', 'Iron', 'Solar', 'Titan', 'Nova', 'Apex', 'Zen'];
const NOUNS = ['Falcon', 'Osprey', 'Lynx', 'Condor', 'Raven', 'Viper', 'Eagle', 'Harrier', 'Hornet', 'Phantom'];
const usedNames = new Set<string>();

function generateProjectName(): string {
  for (let attempt = 0; attempt < 50; attempt++) {
    const adj  = ADJECTIVES[Math.floor(Math.random() * ADJECTIVES.length)];
    const noun = NOUNS[Math.floor(Math.random() * NOUNS.length)];
    const name = `${adj} ${noun}`;
    if (!usedNames.has(name)) {
      usedNames.add(name);
      return name;
    }
  }
  // Fallback with timestamp suffix
  return `Project ${Date.now().toString(36).toUpperCase()}`;
}

export const useProjectStore = create<ProjectState & ProjectActions>()(
  persist(
    (set, get) => ({
      projects: [],
      activeSessionProjectId: null,

      addProject: (input) => {
        const id = crypto.randomUUID();
        const project: SavedProject = {
          ...input,
          id,
          name: generateProjectName(),
          savedAt: new Date().toISOString(),
        };
        set((state) => ({ projects: [...state.projects, project] }));
        return id;
      },

      updateProject: (id, updates) => {
        set((state) => ({
          projects: state.projects.map((p) =>
            p.id === id
              ? { ...p, ...updates, savedAt: new Date().toISOString() }
              : p
          ),
        }));
      },

      removeProject: (id) => {
        set((state) => ({
          projects: state.projects.filter((p) => p.id !== id),
        }));
      },

      clearProjects: () => set({ projects: [], activeSessionProjectId: null }),

      setActiveSessionProject: (id) => set({ activeSessionProjectId: id }),

      syncToBackend: async (id) => {
        const project = get().projects.find((p) => p.id === id);
        if (!project) return;
        try {
          const res = await axios.post(`${API_BASE_URL}/projects/`, {
            name:                project.name,
            customerEmail:       project.customerEmail,
            status:              project.status,
            totalPrice:          project.totalPrice,
            notes:               project.notes,
            items:               project.items.map(item => ({
              fileName: item.fileName,
              fileUrl: item.fileUrl,
              materialName: item.materialName,
              processName: item.processName,
              applicationCategory: item.applicationCategory,
              subApplication: item.subApplication,
              color: item.color,
              infillPercent: item.infillPercent,
              quantity: item.quantity,
              unitPrice: item.unitPrice,
              totalPrice: item.totalPrice,
            })),
          });
          const backendId = res.data?.project?.id;
          if (backendId) {
            get().updateProject(id, { backendId });
          }
        } catch (err) {
          console.warn('Failed to sync project to backend:', err);
        }
      },

      patchBackend: async (id, updates) => {
        const project = get().projects.find((p) => p.id === id);
        const backendId = project?.backendId;
        if (!backendId) return;
        try {
          await axios.patch(`${API_BASE_URL}/projects/${backendId}`, updates);
        } catch (err) {
          console.warn('Failed to patch project on backend:', err);
        }
      },

      deleteFromBackend: async (id) => {
        const project = get().projects.find((p) => p.id === id);
        const backendId = project?.backendId;
        if (!backendId) return;
        try {
          await axios.delete(`${API_BASE_URL}/projects/${backendId}`);
        } catch (err) {
          console.warn('Failed to delete project on backend:', err);
        }
      },

      // ── Legacy compat ──────────────────────────────────────────
      saveProject: (input) => {
        const { projects, activeSessionProjectId } = get();
        const existing = projects.find((p) => p.id === activeSessionProjectId);
        
        const newItem: SavedProjectItem = {
          fileName:     input.fileName,
          materialName: input.materialName,
          color:        input.color,
          quantity:     input.quantity,
          infillPercent: input.infillPercent,
        };

        if (existing) {
          // Just append/update items
          const existingItemIndex = existing.items.findIndex(i => i.fileName === input.fileName);
          let newItems = [...existing.items];
          if (existingItemIndex >= 0) {
            newItems[existingItemIndex] = newItem;
          } else {
            newItems.push(newItem);
          }
          get().updateProject(existing.id, { items: newItems });
        } else {
          const newId = get().addProject({
            customerEmail: undefined,
            status: 'needs_help',
            items: [newItem],
          });
          set({ activeSessionProjectId: newId });
        }
      },
    }),
    {
      name: 'fracktal-projects',
      version: 3,
      migrate: () => ({ projects: [], activeSessionProjectId: null }),
    }
  )
);
