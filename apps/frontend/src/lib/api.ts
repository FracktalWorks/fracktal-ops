import axios from 'axios';
import { useAuthStore } from '@/store/authStore';
import type { SlicerAnalysisResult, PricingBreakdown } from '@/types';

// ── Base URLs ──────────────────────────────────────────────────────────────
// Backend: use env var or relative /api (proxied by Vite or same origin in prod)
const BACKEND_BASE_URL = import.meta.env.VITE_API_URL || (import.meta.env.DEV ? 'http://localhost:8001/api' : '/api');
const SLICER_BASE_URL = import.meta.env.VITE_SLICER_API || (import.meta.env.DEV ? '/slicer-api' : '/slicer-api');

// Slicer & Pricing: use Vite proxy paths so the browser makes same-origin
// requests (no CORS). The proxy rewrites /slicer-api → :8003 and
// /pricing-api → :8004. If an explicit env var is set (e.g. in production),
// use that instead.

// apps/dfm-v2 is the one live DFM engine (see docs plan "DFM Checker" Phase 2
// consolidation) — this hits it directly via the same proxy dfmCheckerApi.ts
// uses, then adaptDfmV2ToLegacyShape() below reshapes its response so every
// existing caller of analyzeDFM() (CustomerHomePage.tsx → InlinePartCard.tsx)
// needs zero changes, mirroring apps/backend/app/services/dfm_adapter.py.
const DFM_BASE_URL = import.meta.env.VITE_DFM_V2_API || '/dfm-v2-api';

const apiClient = axios.create({ baseURL: BACKEND_BASE_URL });
const slicerClient = axios.create({baseURL: SLICER_BASE_URL});
const dfmClient = axios.create({ baseURL: DFM_BASE_URL });

// ── Interceptors ───────────────────────────────────────────────────────────
apiClient.interceptors.request.use((config) => {
  const token = useAuthStore.getState().token;
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// ── Auth Headers helper (for raw fetch() calls) ───────────────────────────
export const getAuthHeaders = (): Record<string, string> => {
  const token = useAuthStore.getState().token;
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  return headers;
};

// ── Auth API ───────────────────────────────────────────────────────────────
export const registerUser = async (data: any) => {
  const response = await apiClient.post('/auth/register', data);
  return response.data;
};

export const registerInternalUser = async (data: any) => {
  const response = await apiClient.post('/auth/internal/register', data);
  return response.data;
};

export const loginUser = async (data: any) => {
  const response = await apiClient.post('/auth/login', data);
  return response.data;
};

export const loginInternalUser = async (data: any) => {
  const response = await apiClient.post('/auth/internal/login', data);
  return response.data;
};

export const loginAdminUser = async (data: any) => {
  const response = await apiClient.post('/auth/admin/login', data);
  return response.data;
};

export const registerAdminUser = async (data: any) => {
  const response = await apiClient.post('/auth/admin/register', data);
  return response.data;
};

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
  }[];
}

/**
 * Uploads an array of 3D model files to the backend endpoint.
 * Accepts: .stl, .step, .stp, .3mf, .obj, .iges, .igs
 * Max file size: 40MB — Max files: 50
 */
export const uploadFiles = async (
  files: File[],
  onUploadProgress?: (progressEvent: any) => void
): Promise<UploadResponse> => {
  if (files.length === 0) throw new Error('No files provided for upload.');

  const formData = new FormData();
  files.forEach((file) => formData.append('files', file));

  const response = await apiClient.post<UploadResponse>('/files/upload', formData, {
    onUploadProgress,
  });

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
}

/**
 * Sends an STL file to the slicer-service /analyze endpoint.
 * Returns geometry + slicer statistics (print time, filament, etc.)
 * This response is used directly as part of the /calculate request body.
 */
export const analyzeFile = async (params: AnalyzeParams): Promise<SlicerAnalysisResult> => {
  const {
    file,
    printerId = 'julia_basic',
    infillPercent = 20,
    layerHeight = 0.2,
    qualityType = 'normal',
    supportEnabled = false,
  } = params;

  const formData = new FormData();
  formData.append('file', file);
  formData.append('printerId', printerId);
  formData.append('infillPercent', String(infillPercent));
  formData.append('layerHeight', String(layerHeight));
  formData.append('qualityType', qualityType);
  formData.append('supportEnabled', String(supportEnabled));
  if (params.speedPrint !== undefined) {
    formData.append('speedPrint', String(params.speedPrint));
  }
  if (params.materialKey) {
    formData.append('materialKey', params.materialKey);
  }

  const response = await slicerClient.post<SlicerAnalysisResult>('/analyze', formData);
  return response.data;
};

// ── Pricing Engine ─────────────────────────────────────────────────────────

export interface CalculateConfig {
  /** Material name as stored in the DB (e.g. 'PLA', 'TPU') */
  materialId: string;
  /** Infill percentage 0-100 */
  infillPercent: number;
  /** Precision preset ID: 'draft' | 'standard' | 'high' */
  precisionId: string;
  /** Number of copies to produce */
  quantity: number;
  /** Printer DB id or name — machine cost comes from its costPerHour */
  printerId?: string;
  /** Process id, name, or keyword (FDM/SLA/DLP/SLS/MJF/PolyJet/Vacuum Casting); defaults to FDM */
  processId?: string;
}

export interface CalculateRequest {
  geometry: SlicerAnalysisResult['geometry'];
  slicer: SlicerAnalysisResult['slicer'];
  config: CalculateConfig;
}

/**
 * Sends the merged slicer analysis + user config to the pricing-engine /calculate endpoint.
 * Returns a full price breakdown for the part.
 */
export const calculatePrice = async (request: CalculateRequest): Promise<PricingBreakdown> => {
  const response = await apiClient.post<{
    total_price: number;
    unit_price: number;
    shipping_price: number;
    break_down: {
      material_cost: number;
      machineTime_price: number;
      support_cost: number;
      labor_cost: number;
    };
    margin_price: number;
    marginPercent: number;
    calculatedPrice: number;
    minimumApplied: boolean;
  }>('/pricing/calculate', request);

  const d = response.data;
  return {
    material_cost: d.break_down.material_cost,
    machineTime_price: d.break_down.machineTime_price,
    support_cost: d.break_down.support_cost,
    labor_cost: d.break_down.labor_cost,
    margin_price: d.margin_price,
    marginPercent: d.marginPercent,
    unit_price: d.unit_price,
    total_price: d.total_price,
    shipping_price: d.shipping_price,
    calculatedPrice: d.calculatedPrice,
    minimumApplied: d.minimumApplied,
  };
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
}

/**
 * Reshapes apps/dfm-v2's raw /analyze response (mesh_integrity/wall_thickness/
 * score 0-100) into the legacy DFMAnalysisResult shape (manifold/thin_wall/
 * printability_score 0.0-1.0) this module has always returned. Every mapping
 * here is a verified rename/passthrough, not a computation — see
 * apps/backend/app/services/dfm_adapter.py for the server-side twin of this.
 */
const adaptDfmV2ToLegacyShape = (raw: any): DFMAnalysisResult => {
  const meshIntegrity = raw.mesh_integrity || {};
  const { is_valid_format, ...manifold } = meshIntegrity;

  const rawAutoOrient = raw.auto_orient;
  const auto_orient: DFMAutoOrientResult | null = rawAutoOrient
    ? {
        original_overhang_percentage: rawAutoOrient.original_overhang_percentage,
        best_overhang_percentage: rawAutoOrient.best_orientation?.overhang_percentage,
        improvement_percent: rawAutoOrient.improvement_percent,
        best_orientation: {
          rotation_x_deg: rawAutoOrient.best_orientation?.rotation_x_deg,
          rotation_y_deg: rawAutoOrient.best_orientation?.rotation_y_deg,
          rotation_z_deg: rawAutoOrient.best_orientation?.rotation_z_deg,
        },
      }
    : null;

  return {
    manifold: manifold as DFMManifoldResult,
    overhang: raw.overhang,
    thin_wall: raw.wall_thickness,
    auto_orient,
    printability_score: (raw.score ?? 0) / 100.0,
    recommendations: raw.recommendations ?? [],
  };
};

/**
 * Sends an STL file to the DFM engine's /analyze endpoint.
 * Returns overhang detection, thin wall check, manifold validation,
 * printability score, and actionable recommendations.
 */
export const analyzeDFM = async (
  file: File,
  overhangThreshold = 45,
  thinWallLimit = 2,
  autoOrient = true,
): Promise<DFMAnalysisResult> => {
  const formData = new FormData();
  formData.append('file', file);
  formData.append('overhangThreshold', String(overhangThreshold));
  formData.append('thinWallLimit', String(thinWallLimit));
  formData.append('autoOrient', String(autoOrient));

  const response = await dfmClient.post<any>('/analyze', formData, {
    // Auto-orient is geometry-only on this endpoint (seconds); the margin is
    // for very large meshes where thin-wall ray casting dominates.
    timeout: 120000,
  });
  return adaptDfmV2ToLegacyShape(response.data);
};
