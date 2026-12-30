import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import axios from 'axios';
import { useCustomerJobStore } from './customerJobStore';
import { hybridStorage } from './hybridStorage';
import { getAuthHeaders } from '@/lib/api';

const BACKEND_BASE_URL = (import.meta as any).env?.VITE_API_URL || (import.meta.env.DEV ? 'http://localhost:8001/api' : '/api');

/**
 * Headers for GET/PATCH/DELETE /projects/{id}. The backend only serves a
 * project to staff, its logged-in owner, or a caller holding the access
 * token it issued when the project was created (projects.py,
 * _assert_project_access) -- a guest's only proof of ownership.
 */
function projectHeaders(accessToken?: string): Record<string, string> {
  const headers = getAuthHeaders();
  if (accessToken) headers['X-Project-Token'] = accessToken;
  return headers;
}

// =============================================================
// PROJECT STORE
// Projects are saved sessions — each part card that has been
// calculated becomes a project. Projects can be sent to the
// internal team via "Get Help" or placed as an order.
// =============================================================

export type ProjectStatus = 'configuring' | 'needs_help' | 'in_review' | 'quoted' | 'ordered';

export interface SavedProjectItem {
  id?: string;
  fileId?: string;
  fileName: string;
  fileUrl?: string;
  /** The stored file's size (GET /projects/{id}, file_sizes.py): a reloaded
   *  part has no File in the browser to read it from. */
  fileSizeBytes?: number;
  materialName?: string;
  processName?: string;
  applicationCategory?: string;
  subApplication?: string;
  color?: string;
  infillPercent?: number;
  infillOptionId?: string | null;
  precisionId?: string;
  precisionOptionId?: string | null;
  quantity: number;
  unitPrice?: number;
  totalPrice?: number;
  volumeMm3?: number;
  surfaceAreaMm2?: number;
  boundingBox?: [number, number, number];
  isManifold?: boolean;
  triangleCount?: number;
  slicer?: any;
  dfm?: any;
  /** Backend-persisted DFM fields (0-100 int, "pass"|"warn"|"fail", ISO timestamp) */
  dfmScore?: number;
  dfmVerdict?: string;
  dfmCheckedAt?: string;
  helpRequested?: boolean;
  helpRequestedAt?: string;
  quoteLineId?: string;
  dfmReasons?: any;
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
  /** ISO timestamp of creation -- the day in the project's display name */
  createdAt?: string;
  /** Backend ID once synced (may differ from local id) */
  backendId?: string;
  /** Proof of ownership of the backend project, sent as X-Project-Token */
  accessToken?: string;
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
  addProject: (input: Omit<SavedProject, 'id' | 'savedAt' | 'name'> & { name?: string }) => string;
  /**
   * Update an existing project in-store and optionally sync to backend.
   */
  updateProject: (id: string, updates: Partial<Omit<SavedProject, 'id'>>) => void;
  removeProject: (id: string) => void;
  markProjectOrdered: (id: string) => void;
  clearProjects: () => void;
  setActiveSessionProject: (id: string | null) => void;
  /**
   * The local id of the project known by this local id or backend id, or
   * undefined if no local project matches. A resume link carries the
   * backend id; the store keys projects by their local id.
   */
  localIdFor: (idOrBackendId: string) => string | undefined;
  /** POST to backend: creates the project. A no-op once it has a backendId. */
  syncToBackend: (id: string) => Promise<void>;
  /** PATCH to backend — update status etc. */
  patchBackend: (id: string, updates: Record<string, unknown>) => Promise<void>;
  /** DELETE on backend */
  deleteFromBackend: (id: string) => Promise<void>;
  /** accessTokenOverride: a token just issued by /projects/resume, for a project not stored locally yet */
  fetchProjectFromBackend: (idOrBackendId: string, accessTokenOverride?: string) => Promise<SavedProject | null>;
  /** Request whole-project engineering quote (Issue #343) */
  requestProjectQuote: (id: string, notes?: string) => Promise<SavedProject | null>;
  /** Request help for a specific item in the project (Issue #343) */
  requestItemHelp: (projectId: string, itemId: string, description?: string) => Promise<SavedProject | null>;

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
  
  // Reset state
  reset: () => void;
}

function generateProjectName(existingCount: number): string {
  const index = existingCount + 1;
  return `Project ${index}`;
}

/**
 * Derives the persisted DFM fields from an item's raw analysis result.
 * `dfm.printability_score` is 0.0-1.0 (legacy shape, see dfm_adapter.py) —
 * scaled to 0-100 here to match projects.py's DFM_LEAD_THRESHOLD (30) and
 * the pass/warn/fail bucketing (>=80 / >=30 / <30) used across the internal
 * Projects UI. Lowered from 50 to 30 2026-08-04 per Pavan — 'fail' here
 * means the same thing as the real order-blocking gate, not just "below
 * average", so this stays aligned with that threshold rather than its own.
 */
function computeDfmFields(item: SavedProjectItem): Pick<SavedProjectItem, 'dfmScore' | 'dfmVerdict' | 'dfmCheckedAt'> {
  let dfmScore = item.dfmScore;
  if (dfmScore === undefined || dfmScore === null) {
    const rawScore = item.dfm?.printability_score;
    if (rawScore !== undefined && rawScore !== null) {
      dfmScore = Math.round(rawScore * 100);
    }
  }
  const dfmVerdict = item.dfmVerdict || (dfmScore !== undefined ? (dfmScore >= 80 ? 'pass' : dfmScore >= 30 ? 'warn' : 'fail') : undefined);
  return {
    ...(dfmScore !== undefined ? { dfmScore } : {}),
    ...(dfmVerdict ? { dfmVerdict } : {}),
    dfmCheckedAt: item.dfmCheckedAt || new Date().toISOString(),
  };
}

function serializeProjectItem(item: SavedProjectItem) {
  return {
    id: item.id,
    fileId: item.fileId,
    quoteLineId: item.quoteLineId,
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
    helpRequested: Boolean(item.helpRequested),
    ...computeDfmFields(item),
  };
}

// Debounce timers for auto-patching backend on updateProject
const _patchTimers: Record<string, ReturnType<typeof setTimeout>> = {};
// The save each pending timer will run, so flushPatches can run it now.
const _pendingPatch: Record<string, () => void> = {};
// The create each in-flight syncToBackend is running, so a caller can wait.
const _createPromises: Record<string, Promise<void>> = {};

// Tail promise per project id so overlapping patchBackend calls serialize
// instead of running concurrently. Without this, a slow backend response
// (real Render-tier latency) lets a new debounced save fire while a
// previous PATCH to the same project is still in flight -- both then race
// on the backend's delete+recreate items transaction, which can exceed
// Prisma's transaction-acquisition timeout (error P2028, surfaced as a raw
// 500). Found live 2026-08-19: 5 rapid saves to one project produced 3
// concurrent P2028 500s in a direct repro against the real deploy.
const _inFlightPatches: Record<string, Promise<void>> = {};

// Re-create guard (2026-10-16 DB review). A PATCH/GET answered 404 makes the
// store re-create the project; if the new one is refused too (e.g. a token
// the server won't accept), that used to loop create -> 404 -> create with
// no limit: one tab made 5,332 identical projects on 2026-10-05. Now a
// project is re-created at most once per session, and never while a create
// for it is still in flight.
const _recreatedOnce = new Set<string>();
const _creating = new Set<string>();

function mayRecreate(id: string): boolean {
  if (_recreatedOnce.has(id)) {
    console.error(`Project ${id} was already re-created once this session and is still refused; not re-creating again.`);
    return false;
  }
  _recreatedOnce.add(id);
  return true;
}

/**
 * Sends a project's pending debounced save now and waits for every save and
 * create in flight for it. A PATCH with items deletes and recreates the
 * server's items in one transaction, so a request that names an item (e.g.
 * request-help) must not run while one is pending or in flight: it would
 * 404 on a part not saved yet, or 500 on an item id the PATCH just deleted.
 */
async function flushPatches(id: string): Promise<void> {
  // A pending save needs the backendId a first create sets: fired before
  // that create finishes, it would see no backendId and drop its fields
  // (name, notes, totalPrice). So let the create finish first, then take
  // whichever save is pending at that point.
  await _createPromises[id];
  clearTimeout(_patchTimers[id]);
  delete _patchTimers[id];
  const fire = _pendingPatch[id];
  delete _pendingPatch[id];
  fire?.();
  // A create that finishes PATCHes the items, and a PATCH refused with 404
  // starts a create, so wait until neither changes (bounded).
  for (let i = 0; i < 5; i++) {
    const create = _createPromises[id];
    const patch = _inFlightPatches[id];
    await create;
    await patch;
    if (_createPromises[id] === create && _inFlightPatches[id] === patch) return;
  }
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
          name: input.name?.trim() || generateProjectName(get().projects.length),
          savedAt: new Date().toISOString(),
          createdAt: new Date().toISOString(),
        };
        set((state) => ({ projects: [...state.projects, project] }));
        // Auto-sync to backend (fire-and-forget)
        setTimeout(() => get().syncToBackend(id), 0);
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
        // Auto-patch backend with debounce (1s) — skip if only setting backendId to avoid loop, but sync items once to save any uploads that completed during creation
        if (updates.backendId && Object.keys(updates).length === 1) {
          const project = get().projects.find((p) => p.id === id);
          if (project) {
            get().patchBackend(id, {
              items: project.items.map((item) => serializeProjectItem(item)),
            });
          }
          return;
        }
        clearTimeout(_patchTimers[id]);
        const fire = () => {
          delete _pendingPatch[id];
          delete _patchTimers[id];
          const project = get().projects.find((p) => p.id === id);
          if (!project?.backendId) return;
          // Send full current items + relevant fields
          const patchPayload: Record<string, unknown> = {};
          if (updates.items !== undefined) {
            patchPayload.items = project.items.map((item) => serializeProjectItem(item));
          }
          if (updates.totalPrice !== undefined) patchPayload.totalPrice = project.totalPrice;
          if (updates.status !== undefined) patchPayload.status = project.status;
          if (updates.name !== undefined) patchPayload.name = project.name;
          if (updates.notes !== undefined) patchPayload.notes = project.notes;
          if (updates.customerEmail !== undefined) patchPayload.customerEmail = project.customerEmail;
          if (Object.keys(patchPayload).length > 0) {
            get().patchBackend(id, patchPayload);
          }
        };
        _pendingPatch[id] = fire;
        _patchTimers[id] = setTimeout(fire, 1000);
      },

      removeProject: (id) => {
        const isActive = get().activeSessionProjectId === id;
        if (isActive) {
          useCustomerJobStore.getState().clearJob();
        }
        set((state) => ({
          projects: state.projects.filter((p) => p.id !== id),
          activeSessionProjectId: state.activeSessionProjectId === id ? null : state.activeSessionProjectId,
        }));
      },

      markProjectOrdered: (id) => {
        set((state) => ({
          projects: state.projects.map((p) =>
            p.id === id
              ? { ...p, status: 'ordered', savedAt: new Date().toISOString() }
              : p
          ),
          activeSessionProjectId: state.activeSessionProjectId === id ? null : state.activeSessionProjectId,
        }));
        const project = get().projects.find((p) => p.id === id);
        if (project?.backendId) {
          // Local only: the server sets project status at checkout and ignores
          // a status sent from the browser.
        }
      },

      clearProjects: () => {
        const { activeSessionProjectId } = get();
        if (activeSessionProjectId) {
          useCustomerJobStore.getState().clearJob();
        }
        set({ projects: [], activeSessionProjectId: null });
      },

      setActiveSessionProject: (id) => set({ activeSessionProjectId: id }),

      localIdFor: (idOrBackendId) =>
        get().projects.find((p) => p.id === idOrBackendId || p.backendId === idOrBackendId)?.id,

      syncToBackend: async (id) => {
        const project = get().projects.find((p) => p.id === id);
        // A create, not an upsert: a project that already has a backendId is
        // saved by patchBackend. POSTing again made a second backend project
        // and repointed backendId at it (see #415, the 5,331 duplicate
        // projects). The 404 re-create paths clear backendId before calling.
        if (!project || project.backendId || _creating.has(id)) return;
        _creating.add(id);
        const run = async () => {
          try {
            const res = await axios.post(`${BACKEND_BASE_URL}/projects/`, {
              name: project.name,
              customerEmail: project.customerEmail,
              status: project.status,
              totalPrice: project.totalPrice,
              notes: project.notes,
              items: project.items.map(item => serializeProjectItem(item)),
            }, { headers: getAuthHeaders() });
            const backendId = res.data?.project?.id;
            const accessToken: string | undefined = res.data?.accessToken;
            if (backendId) {
              // Store the token directly, not through updateProject: that
              // treats a lone { backendId } update as "first sync, push the
              // items", and an extra key would turn it into a no-op patch.
              if (accessToken) {
                set((state) => ({
                  projects: state.projects.map((p) => (p.id === id ? { ...p, accessToken } : p)),
                }));
              }
              get().updateProject(id, { backendId });
            }
          } catch (err) {
            console.warn('Failed to sync project to backend:', err);
          } finally {
            _creating.delete(id);
          }
        };
        // Recorded before the first await, so flushPatches can wait for it.
        const create = run();
        _createPromises[id] = create;
        try {
          await create;
        } finally {
          if (_createPromises[id] === create) delete _createPromises[id];
        }
      },

      patchBackend: async (id, updates) => {
        const run = async () => {
          const project = get().projects.find((p) => p.id === id);
          const backendId = project?.backendId;
          if (!backendId) return;
          try {
            await axios.patch(`${BACKEND_BASE_URL}/projects/${backendId}`, updates, {
              headers: projectHeaders(project?.accessToken),
            });
          } catch (err: any) {
            if (err?.response?.status === 404) {
              // Also the answer for a project we no longer hold a valid
              // token for (e.g. saved before tokens existed): re-creating
              // it issues a fresh one.
              if (!mayRecreate(id)) return;
              console.warn('Project not found on backend. Clearing backendId and re-syncing...');
              set((state) => ({
                projects: state.projects.map((p) =>
                  p.id === id ? { ...p, backendId: undefined, accessToken: undefined } : p
                )
              }));
              get().syncToBackend(id);
            } else {
              console.warn('Failed to patch project on backend:', err);
            }
          }
        };
        // Chain onto any in-flight patch for this project so at most one
        // PATCH is ever in flight at a time -- see _inFlightPatches above.
        const next = (_inFlightPatches[id] ?? Promise.resolve()).then(run);
        _inFlightPatches[id] = next;
        await next;
      },

      deleteFromBackend: async (id) => {
        const project = get().projects.find((p) => p.id === id);
        const backendId = project?.backendId;
        if (!backendId) return;
        try {
          await axios.delete(`${BACKEND_BASE_URL}/projects/${backendId}`, {
            headers: projectHeaders(project?.accessToken),
          });
        } catch (err) {
          console.warn('Failed to delete project on backend:', err);
        }
      },

      fetchProjectFromBackend: async (idOrBackendId, accessTokenOverride) => {
        const state = get();
        const localProject = state.projects.find(
          (p) => p.id === idOrBackendId || p.backendId === idOrBackendId
        );

        if (localProject && !localProject.backendId) {
          return null;
        }

        if (!localProject && idOrBackendId === state.activeSessionProjectId) {
          return null;
        }

        const fetchId = localProject?.backendId || idOrBackendId;
        const accessToken = accessTokenOverride || localProject?.accessToken;

        try {
          const res = await axios.get(`${BACKEND_BASE_URL}/projects/${fetchId}`, {
            headers: projectHeaders(accessToken),
          });
          const projectData = res.data?.project;
          if (projectData) {
            const formattedProject: SavedProject = {
              id: projectData.id,
              name: projectData.name,
              customerEmail: projectData.customerEmail || undefined,
              status: projectData.status as ProjectStatus,
              totalPrice: projectData.totalPrice || undefined,
              notes: projectData.notes || undefined,
              savedAt: projectData.updatedAt || projectData.createdAt || new Date().toISOString(),
              createdAt: projectData.createdAt || undefined,
              backendId: projectData.id,
              // Carried over, not refetched: the backend never returns it
              // again, and losing it would 404 the next save.
              accessToken,
              items: (projectData.items || []).map((item: any) => ({
                id: item.id,
                // Kept so the next PATCH doesn't strip them: quoteLineId is
                // what stops an ordered part being ordered again.
                fileId: item.fileId || undefined,
                quoteLineId: item.quoteLineId || undefined,
                fileName: item.fileName,
                fileUrl: item.fileUrl || undefined,
                fileSizeBytes: item.fileSizeBytes || undefined,
                materialName: item.materialName || undefined,
                processName: item.processName || undefined,
                applicationCategory: item.applicationCategory || undefined,
                subApplication: item.subApplication || undefined,
                color: item.color || undefined,
                infillPercent: item.infillPercent ?? undefined,
                quantity: item.quantity || 1,
                unitPrice: item.unitPrice || undefined,
                totalPrice: item.totalPrice || undefined,
                dfmScore: item.dfmScore ?? undefined,
                dfmVerdict: item.dfmVerdict || undefined,
                dfmCheckedAt: item.dfmCheckedAt || undefined,
                helpRequested: Boolean(item.helpRequested),
              })),
            };

            set((state) => {
              const existsIndex = state.projects.findIndex(
                (p) => p.id === idOrBackendId || p.backendId === idOrBackendId || p.id === projectData.id
              );
              const newProjects = [...state.projects];
              if (existsIndex >= 0) {
                // Preserve the original client ID if it exists
                formattedProject.id = state.projects[existsIndex].id;
                newProjects[existsIndex] = formattedProject;
              } else {
                newProjects.push(formattedProject);
              }
              return { projects: newProjects };
            });

            return formattedProject;
          }
          return null;
        } catch (err: any) {
          if (err?.response?.status === 404) {
            // patchBackend (above) already re-syncs on a 404 to repair a
            // stale backendId; this handler only cleared it, leaving the
            // local project permanently orphaned — every future load kept
            // 404ing the exact same dead reference forever instead of
            // self-healing. Found live 2026-08-11 (two separate incidents,
            // different project ids, both traced to a real Postgres
            // connection reset visible in the backend's own log —
            // "Error { kind: Io, cause: ConnectionReset }" — a project
            // whose creation/patch landed right around that drop can end
            // up referenced locally but never actually persisted). Mirror
            // patchBackend's recovery: clear the dead id, then re-create
            // the project from local state instead of just giving up.
            const localId = localProject?.id ?? (
              get().projects.find((p) => p.id === idOrBackendId)?.id
            );
            set((state) => ({
              projects: state.projects.map((p) =>
                (p.id === idOrBackendId || p.backendId === idOrBackendId)
                  ? { ...p, backendId: undefined, accessToken: undefined }
                  : p
              )
            }));
            if (localId && mayRecreate(localId)) {
              get().syncToBackend(localId);
            }
          } else {
            console.warn('Failed to fetch project from backend:', err);
          }
          return null;
        }
      },

      // ── Legacy compat ──────────────────────────────────────────
      saveProject: (input) => {
        const { projects, activeSessionProjectId } = get();
        const existing = projects.find((p) => p.id === activeSessionProjectId);

        const newItem: SavedProjectItem = {
          fileName: input.fileName,
          materialName: input.materialName,
          color: input.color,
          quantity: input.quantity,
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
            status: 'configuring',
            items: [newItem],
          });
          set({ activeSessionProjectId: newId });
        }
      },
      
      requestProjectQuote: async (id, notes) => {
        const project = get().projects.find((p) => p.id === id);
        const backendId = project?.backendId || id;
        try {
          const res = await axios.post(`${BACKEND_BASE_URL}/projects/${backendId}/request-quote`, {
            notes,
          }, {
            headers: projectHeaders(project?.accessToken),
          });
          const updated = res.data?.project;
          if (updated) {
            get().updateProject(id, { status: 'needs_help', notes: updated.notes });
          }
          return updated;
        } catch (err) {
          console.error('Failed to request project quote:', err);
          throw err;
        }
      },

      requestItemHelp: async (projectId, itemId, description) => {
        // The server must hold this item, and must not be mid-way through
        // replacing the project's items, when the help request lands.
        await flushPatches(projectId);
        const project = get().projects.find((p) => p.id === projectId);
        const backendId = project?.backendId || projectId;
        // The server gives its items their own ids and never sees the client
        // item id, so also send the fields it can match the item on. It
        // takes the first item matching any of them, so fileName (shared by
        // two parts cut from one file) goes only when nothing better exists.
        const item = project?.items.find((i) => i.id === itemId);
        const hasStrongId = Boolean(item?.fileId || item?.quoteLineId);
        try {
          const res = await axios.post(`${BACKEND_BASE_URL}/projects/${backendId}/request-help`, {
            itemId,
            ...(item?.fileId ? { fileId: item.fileId } : {}),
            ...(item?.quoteLineId ? { quoteLineId: item.quoteLineId } : {}),
            ...(!hasStrongId && item?.fileName ? { fileName: item.fileName } : {}),
            description,
          }, {
            headers: projectHeaders(project?.accessToken),
          });
          const updated = res.data?.project;
          if (updated) {
            get().updateProject(projectId, {
              status: 'needs_help',
              items: project ? project.items.map((i) => i.id === itemId ? { ...i, helpRequested: true } : i) : [],
            });
          }
          return updated;
        } catch (err) {
          console.error('Failed to request item help:', err);
          throw err;
        }
      },
      
      reset: () => {
        set({ projects: [], activeSessionProjectId: null });
      },
    }),
    {
      name: 'fracktal-projects',
      storage: hybridStorage,
      version: 3,
      migrate: () => ({ projects: [], activeSessionProjectId: null }),
    }
  )
);

import { useCustomerAuthStore, shouldClearCustomerWork } from './authStore';

// Listen for logouts and reset the store securely (an expired session keeps
// the work for the same customer's next login; see shouldClearCustomerWork)
useCustomerAuthStore.subscribe((state, prevState) => {
  if (shouldClearCustomerWork(state, prevState)) {
    useProjectStore.getState().reset();
  }
});
