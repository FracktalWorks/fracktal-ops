import axios from 'axios';
import { expireStaleSessions, useCustomerAuthStore, useStaffAuthStore } from '@/store/authStore';
import type { SlicerAnalysisResult, PricingBreakdown } from '@/types';
// Generated from the live backend OpenAPI schema (apps/backend/main.py) via
// `npm run generate:api-types` — see that script + apps/backend/
// export_openapi.py. Only wired in below at the handful of call sites whose
// backend endpoint actually declares a real response_model; most routes in
// this backend still return a plain dict with none, so schema['components']
// won't have an accurate response shape for them yet (a real, separate gap,
// tracked in the API Surface Map artifact, not something this generation
// step can paper over — request bodies ARE always accurate here, since
// FastAPI derives those from the Pydantic parameter type regardless of
// response_model).
import type { components } from '@/types/api-schema';
import { directUploadFile, type UploadOptions } from './directUpload';
import {
  DIRECT_UPLOAD_DISABLED,
  DIRECT_UPLOAD_THRESHOLD_BYTES,
  FILE_TOO_LARGE_MESSAGE,
  FileTooLargeError,
  assertUploadable,
  batchBySize,
  fileTooLargeMessage,
  type UploadConfig,
} from '@/lib/uploadLimits';
type ApiSchemas = components['schemas'];

// Customer and staff (internal+admin) portals live on separate URL
// prefixes (see App.tsx's router) and now carry separate, independently-
// persisted auth sessions (store/authStore.ts) so one portal's login in
// one tab can't silently hijack another portal's session in another tab.
// Every caller in this file goes through apiClient/getAuthHeaders rather
// than reading a store directly, so resolving "which session" by the
// current route here is the one place that needs to know the distinction
// -- callers elsewhere don't need to change.
// `staff` covers the /staff/* pages (the login page; /staff/register now
// redirects to /dashboard/staff/new, #497). Without it, adding a teammate once
// sent the (empty) customer token and failed "Not authenticated".
function _activeAuthToken(): string | null {
  const isStaffRoute = /^\/(dashboard|internal|admin|staff)(\/|$)/.test(window.location.pathname);
  // An expired token would be rejected anyway; end that session first so
  // the UI stops showing the user as logged in.
  expireStaleSessions();
  return isStaffRoute ? useStaffAuthStore.getState().token : useCustomerAuthStore.getState().token;
}

// ── Base URLs ──────────────────────────────────────────────────────────────
// Backend: use env var or relative /api (proxied by Vite or same origin in prod)
const BACKEND_BASE_URL = import.meta.env.VITE_API_URL || '/api';
const SLICER_BASE_URL = import.meta.env.VITE_SLICER_API || '/slicer-api';

// Slicer & Pricing: use Vite proxy paths so the browser makes same-origin
// requests (no CORS). The proxy rewrites /slicer-api → :8003 and
// /pricing-api → :8004. If an explicit env var is set (e.g. in production),
// use that instead.

// DFM analysis (analyzeDFM below) goes through apps/backend's /dfm route
// rather than a direct client — see analyzeDFM's docstring for why.

// Client-side timeout for backend requests (e.g. /pricing/calculate).
// Must clear the backend's own worst-case processing time or a slow-but-
// legitimate request gets cut off client-side before the backend would
// ever time it out itself: apps/slicer-service allows up to 180s for a
// support-heavy slice (DEFAULT_SLICE_TIMEOUT_WITH_SUPPORT_S, see
// slicer.py), and the backend's own httpx call to it uses a 300s ceiling
// (pricing.py). 200s clears the real 180s worst case with a 20s margin
// for DFM/network overhead, while still failing well before the full
// 300s backend ceiling -- a genuine outage still gets reported in well
// under the "spins for 5 minutes with no feedback" #195 was filed for.
export const DEFAULT_API_TIMEOUT_MS = 200000;

export const apiClient = axios.create({
  baseURL: BACKEND_BASE_URL,
  timeout: DEFAULT_API_TIMEOUT_MS,
});
const slicerClient = axios.create({ baseURL: SLICER_BASE_URL });

// ── Interceptors ───────────────────────────────────────────────────────────
apiClient.interceptors.request.use((config) => {
  // A request that names its own token (the two-factor setup token, #527)
  // keeps it; everything else gets the session for the current portal.
  if (config.headers.Authorization) return config;
  const token = _activeAuthToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// ── Error message extraction ───────────────────────────────────────────────
// FastAPI's `detail` is a plain string for a normal HTTPException, but for a
// 422 Pydantic validation failure it's an ARRAY of {type, loc, msg, input}
// objects instead. Rendering that array directly as a toast/JSX child
// crashes with "Objects are not valid as a React child" (minified React
// error #31) -- found live 2026-09-02 on the checkout flow, then confirmed
// as the exact same unguarded pattern in 12 other call sites across the
// app. Every catch block that reads err.response?.data?.detail should go
// through this instead of using the raw value directly.
export function extractErrorMessage(err: any, fallback = 'Something went wrong.'): string {
  const msgStr = typeof err?.message === 'string' ? err.message.toLowerCase() : '';
  if (
    err?.code === 'ECONNABORTED' ||
    err?.code === 'ETIMEDOUT' ||
    err?.name === 'TimeoutError' ||
    msgStr.includes('timeout') ||
    msgStr.includes('timed out')
  ) {
    return 'Request timed out, please retry';
  }
  // Every 413 means the file is over the upload limit. Cloud Run's own 413
  // (a body over 32 MiB) carries no JSON, so the message is ours, not the
  // response's (Metorite 1569).
  const detail = err?.response?.data?.detail;
  // A direct upload's own 413 (start/complete: "larger than 300 MB") is
  // the backend's JSON answer, not Cloud Run's: keep its words.
  if (err?.response?.status === 413 && String(err?.config?.url ?? '').includes('/upload/direct/') && typeof detail === 'string' && detail.trim()) {
    return detail;
  }
  if (err instanceof FileTooLargeError || err?.response?.status === 413) {
    return FILE_TOO_LARGE_MESSAGE;
  }
  // Sanitize any internal paths or commands leaking from CuraEngine / slicer
  if (typeof detail === 'string' && (detail.includes('/tmp/') || detail.includes('Command:') || detail.includes('CuraEngine'))) {
    if (detail.toLowerCase().includes('finish') || detail.toLowerCase().includes('timeout') || detail.toLowerCase().includes('too long')) {
      return 'This model took too long to process. Our engineers will review it.';
    }
    return detail.replace(/Command:.*$/is, '').replace(/\/tmp\/[^\s]+/g, 'model file').trim() || fallback;
  }
  if (typeof detail === 'string' && detail.trim()) return detail;
  // Structured errors, e.g. {code: 'DFM_TRIANGLE_LIMIT', message: '...'} (#355)
  if (detail && typeof detail === 'object' && !Array.isArray(detail) && typeof detail.message === 'string' && detail.message.trim()) {
    return detail.message;
  }
  if (Array.isArray(detail)) {
    const messages = detail
      .map((d: any) => (d && typeof d === 'object' && typeof d.msg === 'string' ? d.msg : null))
      .filter((m: string | null): m is string => !!m);
    if (messages.length > 0) return messages.join('; ');
  }
  // Transport errors carry no reason a customer can act on: say what to do instead.
  if (!err?.response && (err?.code === 'ERR_NETWORK' || err?.message === 'Network Error' || err?.message === 'Failed to fetch')) {
    return "We couldn't reach the server. Check your connection and try again.";
  }
  if (typeof err?.message === 'string' && err.message.trim() && !RAW_HTTP_MESSAGE.test(err.message.trim())) return err.message;
  return fallback;
}

// Axios / fetch status text ("Request failed with status code 500", "HTTP 409")
// and stringified objects are never shown to a person; the caller's fallback is.
const RAW_HTTP_MESSAGE = /^(Request failed with status code \d+|HTTP \d+|\[object Object\])$/;

// ── Auth Headers helper (for raw fetch() calls) ───────────────────────────
export const getAuthHeaders = (): Record<string, string> => {
  const token = _activeAuthToken();
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  return headers;
};

// ── Auth API ───────────────────────────────────────────────────────────────
// Request AND response types below come straight from the backend's own
// Pydantic models (RegisterRequest/RegisterResponse etc. in auth.py) via the
// generated schema — these 4 endpoints were deliberately given real
// response_model declarations 2026-09-12 specifically so this typing would
// be accurate, not just request-side.
export const registerUser = async (data: ApiSchemas['RegisterRequest']): Promise<ApiSchemas['RegisterResponse']> => {
  const response = await apiClient.post<ApiSchemas['RegisterResponse']>('/auth/register', data);
  return response.data;
};

// Staff auth used to be four separate functions calling four separate
// backend routes (/auth/internal/register, /auth/admin/register,
// /auth/internal/login, /auth/admin/login) that were each byte-for-byte
// duplicates differing only in a hardcoded role. Consolidated 2026-09-12,
// backend and frontend together, to one login call and one register call
// (role now an explicit field, not an accident of which function/URL was
// used) — see StaffLoginPage.tsx/AddStaffPage.tsx, the single pages
// that replaced the four old Internal*/Admin* ones.
export const loginStaffUser = async (data: ApiSchemas['LoginRequest']): Promise<ApiSchemas['LoginResponse']> => {
  const response = await apiClient.post<ApiSchemas['LoginResponse']>('/auth/login', data);
  return response.data;
};

// Two-factor login (#527). An admin without it gets a setup token from
// /auth/login (in the 401's detail) and uses it here; it is good for these two
// calls only, never as a session, so it is never stored.
export const startTotpSetup = async (setupToken: string): Promise<ApiSchemas['TotpSetupResponse']> => {
  const response = await apiClient.post<ApiSchemas['TotpSetupResponse']>('/auth/totp/setup', undefined, {
    headers: { Authorization: `Bearer ${setupToken}` },
  });
  return response.data;
};

export const enableTotp = async (setupToken: string, code: string): Promise<ApiSchemas['LoginResponse']> => {
  const response = await apiClient.post<ApiSchemas['LoginResponse']>('/auth/totp/enable', { code }, {
    headers: { Authorization: `Bearer ${setupToken}` },
  });
  return response.data;
};

/** The {code, message} detail /auth/login sends for a two-factor step, or null. */
export function secondFactorStep(err: any): { code: string; message: string; setupToken?: string } | null {
  const detail = err?.response?.data?.detail;
  if (err?.response?.status === 401 && detail && typeof detail === 'object' && typeof detail.code === 'string'
      && detail.code.startsWith('totp_')) {
    return detail;
  }
  return null;
}

/** Ask for a reset link. The answer is the same whether or not the account exists. */
export const requestPasswordReset = async (data: ApiSchemas['ForgotPasswordRequest']): Promise<ApiSchemas['ForgotPasswordResponse']> => {
  const response = await apiClient.post<ApiSchemas['ForgotPasswordResponse']>('/auth/forgot-password', data);
  return response.data;
};

/** Set a new password from an emailed link. Signs nobody in: `signIn` says which sign-in page to go to. */
export const resetPassword = async (data: ApiSchemas['ResetPasswordRequest']): Promise<ApiSchemas['ResetPasswordResponse']> => {
  const response = await apiClient.post<ApiSchemas['ResetPasswordResponse']>('/auth/reset-password', data);
  return response.data;
};

export const registerStaffUser = async (data: ApiSchemas['StaffRegisterRequest']): Promise<ApiSchemas['StaffRegisterResponse']> => {
  const response = await apiClient.post<ApiSchemas['StaffRegisterResponse']>('/auth/staff/register', data);
  return response.data;
};

export const loginUser = async (data: ApiSchemas['LoginRequest']): Promise<ApiSchemas['LoginResponse']> => {
  const response = await apiClient.post<ApiSchemas['LoginResponse']>('/auth/login', data);
  return response.data;
};

// How long a sign-out notice may take before it is dropped.
export const LOGOUT_NOTICE_TIMEOUT_MS = 3000;

/**
 * Tell the backend this session is being signed out, so it is recorded in
 * the activity log (POST /auth/logout). Fire and forget: call it with the
 * token BEFORE clearing it, and don't wait for it. Sign-out never depends on
 * it: offline, slow or refused, the session is cleared locally all the same.
 * fetch with keepalive (not sendBeacon, which can't send the Authorization
 * header), so the request survives the page navigating away.
 */
export function notifyServerLogout(token: string | null | undefined): void {
  if (!token) return;
  try {
    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), LOGOUT_NOTICE_TIMEOUT_MS) : null;
    void fetch(`${BACKEND_BASE_URL}/auth/logout`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      keepalive: true,
      signal: controller?.signal,
    })
      .catch(() => undefined)
      .finally(() => {
        if (timer) clearTimeout(timer);
      });
  } catch {
    // Sign-out must finish whatever happens here.
  }
}

// ── Legacy upload types (kept for compatibility) ───────────────────────────

export interface SlicerAnalysis {
  geometry: {
    volumeMm3: number;
    surfaceAreaMm2: number;
    boundingBox: number[];
    triangleCount: number;
    isManifold: boolean;
    geometryHash: string;
  };
  slicer: {
    printTimeSeconds: number;
    filamentGrams: number;
    filamentMeters: number;
    massGrams: number;
    layers: number;
    supportVolumeMm3: number;
    infillVolumeMm3: number;
    shellVolumeMm3: number;
  };
}

export interface UploadResponse {
  message: string;
  files: {
    original_name: string;
    stored_name: string;
    url: string;
    size: number;
    uploadedFileId?: string | null;
    geometryHash?: string;
    analysis: SlicerAnalysis | null;
    analysisError?: string | null;
    dfm?: DFMAnalysisResult | null;
    dfmError?: string | null;
    /** Direct uploads only: the stored file's extents, read server-side. */
    boundingBoxMm?: [number, number, number] | null;
    triangleCount?: number | null;
    /** Direct uploads only: too big for the automatic slice; priced by our team. */
    largeFile?: boolean;
  }[];
}

// ── Upload config (direct-to-bucket uploads, behind a backend flag) ─────────

let uploadConfigPromise: Promise<UploadConfig> | null = null;
const UPLOAD_CONFIG_RETRY_MS = 60_000;

/** GET /upload/config, once per page load. Any failure reads as "off", so the
 *  old single-request upload is what runs when in doubt. */
export function getUploadConfig(): Promise<UploadConfig> {
  if (!uploadConfigPromise) {
    uploadConfigPromise = apiClient
      .get<UploadConfig>('/upload/config')
      .then((res) => ({ ...DIRECT_UPLOAD_DISABLED, ...res.data }))
      .catch(() => {
        // Ask again, but not from every part card at once: a failure stands
        // for a minute (every card and page shares this one answer).
        setTimeout(() => { uploadConfigPromise = null; }, UPLOAD_CONFIG_RETRY_MS);
        return DIRECT_UPLOAD_DISABLED;
      });
  }
  return uploadConfigPromise;
}

/** Tests only. */
export function resetUploadConfigCache(): void {
  uploadConfigPromise = null;
}

/**
 * Uploads an array of 3D model files to the backend endpoint.
 * Accepts: .stl, .step, .stp, .3mf, .obj, .iges, .igs
 * Max file size: MAX_UPLOAD_BYTES (30 MB, lib/uploadLimits.ts), or
 * DIRECT_UPLOAD_MAX_BYTES (300 MB) with direct uploads on — Max files: 50
 *
 * The limit is on the whole request (Cloud Run refuses a body over 32 MiB),
 * so files go in as many requests as it takes to keep each one within it and
 * at most MAX_FILES_PER_UPLOAD (50) files, one after another, in order. With
 * direct uploads off, a file over the limit throws FileTooLargeError before
 * anything is sent. onUploadProgress reports each request on its own.
 *
 * With direct uploads on (backend DIRECT_UPLOAD_ENABLED), a file over
 * DIRECT_UPLOAD_THRESHOLD_BYTES (= MAX_UPLOAD_BYTES) goes straight to the
 * bucket in resumable chunks (lib/directUpload.ts); smaller ones keep the
 * batched single requests. The answer has the same shape either way, in the
 * order the files were given. The config is only asked for when some file is
 * over the threshold, so with only small files nothing changes at all.
 */
export const uploadFiles = async (
  files: File[],
  onUploadProgress?: (progressEvent: any) => void,
  options: UploadOptions = {},
): Promise<UploadResponse> => {
  if (files.length === 0) throw new Error('No files provided for upload.');

  const big = files.filter((f) => f.size > DIRECT_UPLOAD_THRESHOLD_BYTES);
  const config = big.length > 0 ? await getUploadConfig() : DIRECT_UPLOAD_DISABLED;
  if (!config.directUploadEnabled) {
    files.forEach(assertUploadable);
    return batchedUpload(files, onUploadProgress, options);
  }
  const tooBig = big.find((f) => f.size > config.maxDirectUploadBytes);
  if (tooBig) throw new Error(fileTooLargeMessage(config));

  const total = files.reduce((sum, f) => sum + f.size, 0);
  const loaded = new Map<string, number>();
  const emit = () => {
    const done = Array.from(loaded.values()).reduce((a, b) => a + b, 0);
    options.onProgress?.({ loaded: done, total, percent: total ? Math.floor((done / total) * 100) : 100 });
  };
  const results = new Map<File, UploadResponse['files'][number]>();

  const small = files.filter((f) => !big.includes(f));
  if (small.length > 0) {
    const res = await batchedUpload(small, onUploadProgress, {
      signal: options.signal,
      onProgress: (p) => { loaded.set('small', p.loaded); emit(); },
    });
    small.forEach((f, i) => results.set(f, res.files[i]));
    loaded.set('small', small.reduce((sum, f) => sum + f.size, 0));
    emit();
  }
  for (const [i, file] of big.entries()) {
    const res = await directUploadFile<UploadResponse>(apiClient, file, {
      signal: options.signal,
      chunkSize: config.chunkSizeBytes,
      onProgress: (p) => { loaded.set(`big-${i}`, p.loaded); emit(); },
    });
    results.set(file, res.files[0]);
  }
  return { message: 'Files uploaded successfully', files: files.map((f) => results.get(f)!) };
};

/** PUT /files/upload, in batchBySize batches (30 MB / 50 files), in order. */
async function batchedUpload(
  files: File[],
  onUploadProgress: ((progressEvent: any) => void) | undefined,
  options: UploadOptions,
): Promise<UploadResponse> {
  const total = files.reduce((sum, f) => sum + f.size, 0);
  let sent = 0;
  let result: UploadResponse | null = null;
  for (const batch of batchBySize(files)) {
    const formData = new FormData();
    batch.forEach((file) => formData.append('files', file));
    const batchBytes = batch.reduce((sum, f) => sum + f.size, 0);
    const progress = options.onProgress
      ? (event: any) => {
          onUploadProgress?.(event);
          const done = sent + Math.min(event?.loaded ?? 0, batchBytes);
          options.onProgress?.({ loaded: done, total, percent: total ? Math.floor((done / total) * 100) : 100 });
        }
      : onUploadProgress;

    const response = await apiClient.put<UploadResponse>('/files/upload', formData, {
      onUploadProgress: progress,
      timeout: 0,
      ...(options.signal ? { signal: options.signal } : {}),
    });
    sent += batchBytes;
    result = result ? { ...response.data, files: [...result.files, ...response.data.files] } : response.data;
  }

  return result as UploadResponse;
}

// ── Files: Rotation Bake ───────────────────────────────────────────────────

export interface RotateAndSaveParams {
  /** The original file's link (must be a .stl). Its key is the file's
   *  SHA-256, so holding it is the proof of access (not a bare id). */
  fileUrl: string;
  /** Rotation degrees — from DFM auto_orient.best_orientation */
  rotationXDeg: number;
  rotationYDeg: number;
  rotationZDeg: number;
}

export interface RotateAndSaveResult {
  /** New UploadedFile ID */
  uploadedFileId: string;
  /** New file's link — use this for all subsequent /pricing/calculate calls */
  fileUrl: string;
  /** Original file ID (unchanged in storage) */
  originalFileId: string;
  /** Display filename, e.g. "bracket_opt.stl" */
  storedFilename: string;
  /** Actual rotation applied [rx, ry, rz] */
  appliedRotation: [number, number, number];
}

/**
 * POST /api/files/rotate-and-save
 *
 * Physically bakes the DFM auto-orient rotation into the STL mesh server-side
 * (Rz·Ry·Rx, same convention as slicer-service) and saves the result as a new
 * UploadedFile named "{stem}_opt.stl". Returns the new uploadedFileId.
 *
 * After calling this, pass the returned uploadedFileId to /pricing/calculate
 * with rotationXDeg=0/rotationYDeg=0/rotationZDeg=0 — the rotation is already
 * baked in. No additional slicer calls are needed from this function itself.
 */
export const rotateAndSaveFile = async (
  params: RotateAndSaveParams
): Promise<RotateAndSaveResult> => {
  const response = await apiClient.post<RotateAndSaveResult>(
    '/files/rotate-and-save',
    params
  );
  return response.data;
};

// ── Slicer Service ─────────────────────────────────────────────────────────

export interface AnalyzeParams {
  /** STL file to slice */
  file: File;
  /** Printer profile (default: 'fdmprinter') */
  printerId?: string;
  /** Infill percentage 0-100 (default: 20) */
  infillPercent?: number;
  /** Layer height in mm (default: 0.2) */
  layerHeight?: number;
  /** Quality preset: 'draft' | 'normal' | 'high' (default: 'normal') */
  qualityType?: string;
  /** Override print speed in mm/s */
  speedPrint?: number;
  /** Enable support structures (default: false) */
  supportEnabled?: boolean;
  /** Material key (e.g. 'pla', 'abs', 'cf-nylon') — slicer resolves real density/diameter/temps from its material library */
  materialKey?: string;
  /** Real nozzle size (mm) from the selected Machine's own DB record — overrides
   *  the static printer-profile guess. Only meaningful once a real machine is
   *  selected (internal flow); omit for the customer flow, which has no
   *  machine-selection UI yet (see backlog #21, auto printer selection). */
  nozzleSizeMm?: number;
  /** Pre-slice rotation in degrees tuple [x, y, z] */
  rotationDeg?: [number, number, number];
  /** Pre-slice rotation in degrees (e.g. DFM's accepted auto-orient recommendation) */
  rotationXDeg?: number;
  rotationYDeg?: number;
  rotationZDeg?: number;
}

/**
 * Sends an STL file to the slicer-service /analyze endpoint.
 * Returns geometry + slicer statistics (print time, filament, etc.)
 * This response is used directly as part of the /calculate request body.
 */
export const analyzeFile = async (params: AnalyzeParams): Promise<SlicerAnalysisResult> => {
  const {
    file,
    printerId = 'julia_250', // julia_basic never had a real Fracktory-5 counterpart; julia_250 is its real replacement (2026-08-08)
    infillPercent = 20,
    layerHeight = 0.2,
    qualityType = 'normal',
    // Supports are automatic (added only where an overhang needs them), so the
    // preview matches the priced slice. A part without overhangs is unaffected.
    supportEnabled = true,
  } = params;

  assertUploadable(file);
  const formData = new FormData();
  formData.append('file', file);
  formData.append('printerId', printerId);
  formData.append('infillPercent', String(infillPercent));
  formData.append('layerHeight', String(layerHeight));
  formData.append('qualityType', qualityType);
  formData.append('supportEnabled', String(supportEnabled));
  if (params.speedPrint != null) {
    formData.append('speedPrint', String(params.speedPrint));
  }
  if (params.materialKey) {
    const mk = params.materialKey;
    const resolvedKey = mk.startsWith('fracktal_') ? mk : `fracktal_${mk}`;
    formData.append('materialKey', resolvedKey);
  }
  if (params.nozzleSizeMm != null) {
    formData.append('nozzleSizeMm', String(params.nozzleSizeMm));
  }
  const rx = params.rotationDeg ? params.rotationDeg[0] : params.rotationXDeg;
  const ry = params.rotationDeg ? params.rotationDeg[1] : params.rotationYDeg;
  const rz = params.rotationDeg ? params.rotationDeg[2] : params.rotationZDeg;

  if (rx != null) {
    formData.append('rotationX', String(rx));
    formData.append('rotationXDeg', String(rx));
  }
  if (ry != null) {
    formData.append('rotationY', String(ry));
    formData.append('rotationYDeg', String(ry));
  }
  if (rz != null) {
    formData.append('rotationZ', String(rz));
    formData.append('rotationZDeg', String(rz));
  }

  const response = await apiClient.post<SlicerAnalysisResult>('/slicer/analyze', formData);
  return response.data;
};

// ── Pricing Engine ─────────────────────────────────────────────────────────

export interface CalculateConfig {
  /** The customer's own file name, snapshotted on the quote (not the storage hash). */
  fileName?: string;
  /** Material name as stored in the DB (e.g. 'PLA', 'TPU') */
  materialId: string;
  /** Infill percentage 0-100 */
  infillPercent: number;
  /** Precision preset ID: 'draft' | 'standard' | 'high' */
  precisionId: string;
  /** Number of copies to produce */
  quantity: number;
  /** Machine DB id or name — machine cost comes from its costPerHour */
  machineId?: string;
  /** Process id, name, or keyword (FDM/SLA/DLP/SLS/MJF/PolyJet/Vacuum Casting); defaults to FDM */
  processId?: string;
  /** Orientation overrides */
  rotationXDeg?: number;
  rotationYDeg?: number;
  rotationZDeg?: number;
  /** Supports are automatic ('auto'): generated only where an overhang needs
   * them. 'off' is honoured for staff only — the backend prices a customer
   * request as 'auto' whatever it sends. */
  supportMode?: 'auto' | 'off';
  /** @deprecated use supportMode */
  supportEnabled?: boolean;
  /** Selected color — was missing entirely, so it never reached the
   * QuoteLineItem/OrderItem the internal order view reads (issue #132). */
  color?: string;
}

export interface CalculateRequest {
  uploadedFileId: string;
  config: CalculateConfig;
  dfmMeasurements?: {
    overhang: number;
    thin_wall: number;
    manifold: boolean;
    support_burn: number;
    oversize: boolean;
    score?: number;
    trapped_volume?: number;
  };
}

/**
 * Sends the uploadedFileId + user config to the pricing-engine /calculate endpoint.
 * Returns a full price breakdown for the part and a quoteLineId.
 *
 * This is the ONE real slice for a quote (single-slice architecture,
 * 2026-08-08) — the backend slices the part server-side at this exact
 * config (including rotation) and returns its own geometry/slicer stats
 * alongside the price, so callers no longer need a separate, earlier
 * analyzeFile() call just to preview the same part. Two separate slice
 * calls used to mean two chances for the previewed geometry and the
 * priced result to diverge (and no way to guarantee applied rotation was
 * even sent to both).
 */
export const calculatePrice = async (request: CalculateRequest): Promise<PricingBreakdown> => {
  const response = await apiClient.post<ApiSchemas['PriceResponse']>('/pricing/calculate', request);
  const d = response.data;
  return {
    quoteLineId: d.quoteLineId,
    dfmVerdict: d.dfmVerdict,
    dfmScore: d.dfmScore,
    // d.break_down is the only shape the backend has ever sent this under
    // (verified against the real PriceResponse model — there is no flat
    // top-level material_cost/machineTime_price/etc. variant); the "?? d.x"
    // fallbacks this used to have were dead code for a response shape the
    // backend never actually produces. Same finding applies to the
    // `totalCharges` field this used to also read — no such field exists
    // on PriceResponse and nothing downstream ever populated from it.
    material_cost: d.break_down.material_cost,
    machineTime_price: d.break_down.machineTime_price,
    support_cost: d.break_down.support_cost,
    post_processing_cost: d.break_down.post_processing_cost,
    margin_price: d.margin_price,
    marginPercent: d.marginPercent,
    unit_price: d.unit_price,
    total_price: d.total_price,
    shipping_price: d.shipping_price,
    calculatedPrice: d.calculatedPrice,
    minimumApplied: d.minimumApplied,
    // Automatic supports: whether this slice needed any, and what they add
    // (their cost is support_cost above).
    supportMode: (d.supportMode as PricingBreakdown['supportMode']) ?? undefined,
    supportsRequired: d.supportsRequired ?? undefined,
    supportGrams: d.supportGrams ?? undefined,
    supportTimeSeconds: d.supportTimeSeconds ?? undefined,
    // charges/fitReport/resolvedMachine: PriceResponse declares these as
    // bare `Optional[list]`/`Optional[dict]` on the backend (pricing.py),
    // not the typed shapes PricingBreakdown expects — the item shapes below
    // come from actually reading what pricing_engine.py/dfm_policy.py put
    // there, not a guess, but the backend itself doesn't enforce them, so a
    // real backend-side model (ChargeItem/FitReportEntry/ResolvedMachine)
    // is the actual fix — tracked as a follow-up, not done here to avoid
    // touching pricing_engine.py's charge-building logic without the same
    // careful verification the auth/dfmScore fixes above got.
    charges: d.charges as PricingBreakdown['charges'],
    fitReport: d.fitReport as PricingBreakdown['fitReport'],
    // This request's own real slice — geometry/slicer stats, same shape
    // analyzeFile() used to be the only source of.
    geometry: d.geometry,
    slicer: d.slicer,
    // Which real machine this price is actually based on (auto-selected
    // by build-volume fit + material temperature compatibility, or the
    // internal quote builder's explicit pick) — {id, name, buildVolumeMm}.
    resolvedMachine: d.resolvedMachine as PricingBreakdown['resolvedMachine'],
  };
};

export const confirmOrder = async (payload: any): Promise<any> => {
  const response = await apiClient.post('/customers/confirm-order', payload);
  return response.data;
};

// ── Quote Status ──────────────────────────────────────────────────────────

export const getQuote = async (quoteId: string): Promise<any> => {
  const response = await apiClient.get(`/quotes/${quoteId}`);
  return response.data;
};

export const sendQuote = async (quoteId: string): Promise<any> => {
  const response = await apiClient.post(`/quotes/${quoteId}/send`);
  return response.data;
};

// Every part of one staff quote at once (the builder's Save & Send uses the
// same endpoint): /quotes/{id}/send on one part sends that part only.
export const sendQuoteGroup = async (groupId: string): Promise<any> => {
  const response = await apiClient.post(`/quotes/groups/${groupId}/send`);
  return response.data;
};

export const updateQuoteStatus = async (quoteId: string, status: 'accepted' | 'rejected'): Promise<any> => {
  const response = await apiClient.patch(`/quotes/${quoteId}/status`, { status });
  return response.data;
};

// ── Projects / Session Resume ─────────────────────────────────────────────

export const sendResumeLink = async (projectId: string, email: string): Promise<any> => {
  const response = await apiClient.post(`/projects/${projectId}/resume-link`, { email });
  return response.data;
};

export const resumeSession = async (token: string): Promise<any> => {
  const response = await apiClient.post(`/projects/resume`, { token });
  return response.data;
};



// ── DFM Service ───────────────────────────────────────────────────────────

export interface DFMOverhangResult {
  overhang_percentage: number;
  total_surface_area_mm2: number;
  overhang_surface_area_mm2: number;
  threshold_angle_deg: number;
  total_face_count: number;
  overhang_face_count: number;
}

export interface DFMThinWallResult {
  has_thin_walls: boolean;
  min_wall_thickness_mm: number;
  thin_wall_percentage: number;
  limit_mm: number;
  sample_count: number;
  thin_sample_count: number;
  thin_regions: { location: number[]; measured_thickness_mm: number }[];
}

export interface DFMManifoldResult {
  is_manifold: boolean;
  is_watertight: boolean;
  has_volume: boolean;
  has_inverted_normals: boolean;
  hole_count: number;
  degenerate_face_count: number;
  volume_mm3: number;
  triangle_count: number;
  issues: string[];
}

export interface DFMAutoOrientResult {
  original_overhang_percentage: number;
  best_overhang_percentage: number;
  improvement_percent: number;
  best_orientation: {
    rotation_x_deg: number;
    rotation_y_deg: number;
    rotation_z_deg: number;
  };
}

export interface DFMAnalysisResult {
  overhang: DFMOverhangResult;
  auto_orient: DFMAutoOrientResult | null;
  thin_wall: DFMThinWallResult;
  manifold: DFMManifoldResult;
  printability_score: number;
  recommendations: string[];
  fdm_approximation_note?: string | null;
  process_family?: string | null;
}

/**
 * Sends an STL file to apps/backend's /api/dfm/analyze — a thin proxy to
 * apps/dfm (the DFM engine) that already returns this legacy shape (see
 * apps/backend/app/services/dfm_adapter.py). Routed through the backend
 * rather than calling apps/dfm directly from the browser: its public per-IP
 * rate limit (meant for anonymous /dfm-check abuse) would otherwise throttle
 * real customer uploads too, and a shared secret can't safely live in
 * frontend JS to exempt it the way apps/backend's server-to-server calls
 * are exempted.
 */
export const analyzeDFM = async (
  file: File,
  overhangThreshold = 45,
  thinWallLimit = 2,
  autoOrient = true,
): Promise<DFMAnalysisResult> => {
  assertUploadable(file);
  const formData = new FormData();
  formData.append('file', file);
  formData.append('overhangThreshold', String(overhangThreshold));
  formData.append('thinWallLimit', String(thinWallLimit));
  formData.append('autoOrient', String(autoOrient));

  const response = await apiClient.post<DFMAnalysisResult>('/dfm/analyze', formData, {
    // Auto-orient is geometry-only on this endpoint (seconds); the margin is
    // for very large meshes where thin-wall ray casting dominates.
    timeout: 300000,
  });
  return response.data;
};

// ── Reference Data APIs (React Query endpoints) ────────────────────────────

export const fetchMaterialsApi = async () => {
  // /materials/ (no "internal" prefix) is the genuinely public, no-auth
  // route materials.py's public_router exposes for exactly this call —
  // /internal/materials/ requires a staff bearer token and was 401ing
  // every anonymous customer session. Found live 2026-08-27: confirmed via
  // a direct unauthenticated curl against the deployed backend.
  const response = await apiClient.get('/materials/');
  return response.data;
};

// machines.py/processes.py have no public route at all (GET / is
// require_role(["internal","admin"]) on both, unlike materials.py) --
// unlike fetchMaterialsApi above, there's no public endpoint to redirect
// these to. Kept pointed at /internal/... since these are only ever called
// from useMachinesQuery/useProcessesQuery, which are now gated to staff
// callers only (see useReferenceData.ts) -- a non-staff caller never
// invokes these functions at all.
export const fetchMachinesApi = async () => {
  const response = await apiClient.get('/internal/machines/');
  return response.data;
};

export const fetchProcessesApi = async () => {
  const response = await apiClient.get('/internal/processes/');
  return response.data;
};

export const fetchInfillOptionsApi = async () => {
  const response = await apiClient.get('/infill/');
  return response.data;
};

export const fetchPrecisionLevelsApi = async () => {
  const response = await apiClient.get('/precision/');
  return response.data;
};

export const fetchMachineMaterialsApi = async () => {
  // Moved off /internal/engine/machine-materials/ 2026-09-12 — machine
  // materials was never really an "engine" config concern, just filed
  // there for convenience (flagged in the API surface audit). Own
  // top-level resource now, a peer of /internal/machines.
  const response = await apiClient.get('/internal/machine-materials/');
  return response.data;
};

// Generic string-valued admin config (app_settings.py's AppSetting table) —
// starts with production_handoff_email and the email_support_*/
// email_no_reply_* identity keys (email_identity.py), added 2026-09-09 so
// those addresses are editable from Admin → Settings instead of only via
// a direct API call or an env var + redeploy. Lives at /api/internal/
// app-settings/ (URL namespace unified 2026-09-12) but is still
// require_role(["admin"])-only at the route level -- only Settings page
// staff (admins) can actually call this, regardless of the URL.
export interface AppSetting {
  key: string;
  value: string;
  description: string | null;
}

export const fetchAppSettingsApi = async (): Promise<{ settings: AppSetting[] }> => {
  const response = await apiClient.get('/internal/app-settings/');
  return response.data;
};

export const updateAppSettingApi = async (key: string, value: string): Promise<{ setting: AppSetting }> => {
  const response = await apiClient.patch(`/internal/app-settings/${encodeURIComponent(key)}`, { value });
  return response.data;
};

export interface TestEmailResult {
  configured: boolean;
  sent: boolean;
  to: string;
  fromAddress: string | null;
  error: string | null;
}

/** Admin only: send one test email through the real sending path (#395). */
export const sendTestEmailApi = async (to?: string): Promise<TestEmailResult> => {
  const response = await apiClient.post('/internal/app-settings/test-email', to ? { to } : {});
  return response.data;
};

/**
 * Request and trigger download of an order summary PDF as a browser blob download.
 */
export async function downloadOrderInvoice(
  orderId: string,
  fallbackOrderNumber?: string,
  options?: { signal?: AbortSignal },
): Promise<void> {
  const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';
  let response;
  try {
    response = await axios.get(`${BACKEND}/api/customers/orders/${orderId}/invoice`, {
      headers: getAuthHeaders(),
      responseType: 'blob',
      timeout: DEFAULT_API_TIMEOUT_MS,
      signal: options?.signal,
    });
  } catch (err: any) {
    if (err?.code === 'ECONNABORTED' || (typeof err?.message === 'string' && err.message.toLowerCase().includes('timeout'))) {
      throw new Error('Order summary download timed out. Please try again.');
    }
    if (err?.response?.data instanceof Blob) {
      try {
        const text = await err.response.data.text();
        err.response.data = JSON.parse(text);
      } catch {
        // Fall back to original error
      }
    }
    throw err;
  }

  let filename = `order-summary-${fallbackOrderNumber || orderId}.pdf`;
  const disposition = response.headers?.['content-disposition'] || response.headers?.['Content-Disposition'];
  if (typeof disposition === 'string') {
    const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
    const regularMatch = disposition.match(/filename="?([^";]+)"?/i);
    if (utf8Match && utf8Match[1]) {
      try {
        filename = decodeURIComponent(utf8Match[1].trim());
      } catch {
        filename = utf8Match[1].trim();
      }
    } else if (regularMatch && regularMatch[1]) {
      filename = regularMatch[1].trim();
    }
  }

  const blob = response.data instanceof Blob ? response.data : new Blob([response.data], { type: 'application/pdf' });
  const objectUrl = window.URL.createObjectURL(blob);
  try {
    const link = document.createElement('a');
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  } finally {
    window.URL.revokeObjectURL(objectUrl);
  }
}

export interface CustomerSearchResult {
  id: string;
  name: string;
  email: string;
  company?: string | null;
  phone?: string | null;
}

export interface CustomerSearchResponse {
  customers: CustomerSearchResult[];
  total: number;
}

export async function searchCustomers(
  query: string,
  options?: { limit?: number; signal?: AbortSignal },
): Promise<CustomerSearchResponse> {
  const trimmed = query.trim();
  if (trimmed.length < 2) {
    return { customers: [], total: 0 };
  }
  const response = await apiClient.get<CustomerSearchResponse>('/customers/search', {
    params: { q: trimmed, limit: options?.limit ?? 10 },
    signal: options?.signal,
  });
  return {
    customers: response.data?.customers ?? [],
    total: response.data?.total ?? 0,
  };
}
