/**
 * DFM report in the engine's raw shape (score/checks/cavity/build_volume),
 * for the public /dfm-check tool and the customer part card. Separate from
 * lib/api.ts's analyzeDFM(), which returns the legacy-adapted shape, and from
 * its auth-interceptor-wired client: the public tool works without a login.
 *
 * Always through apps/backend (/api/dfm/analyze?raw=true), never the dfm
 * service directly: the service is being made private (#456), so only the
 * backend's service account can call it. The backend's DFM cache also lets
 * /pricing/calculate reuse this exact report (#340).
 */
import axios from 'axios';
import { assertUploadable } from '@/lib/uploadLimits';

const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

export type Verdict = 'pass' | 'warn' | 'fail';

export interface CheckSummary {
  name: string;
  verdict: Verdict;
  detail: string;
}

export interface MeshIntegrityResult {
  is_valid_format: boolean;
  is_watertight: boolean;
  is_manifold: boolean;
  has_inverted_normals: boolean;
  has_volume: boolean;
  hole_count: number;
  non_manifold_edge_count: number;
  degenerate_face_count: number;
  volume_mm3: number;
  triangle_count: number;
  issues: string[];
  hole_locations: [number, number, number][];
  degenerate_face_locations: [number, number, number][];
  unit_scale_warning: string | null;
  /** Original mesh face indices, for solid-highlight rendering (not just the capped location points above). */
  degenerate_face_indices: number[];
  non_manifold_face_indices: number[];
  /** True when the mesh was over the engine's triangle limit and every check
   * but mesh integrity ran on a decimated copy: their face indices refer to
   * that copy, not the uploaded STL. Absent from older engine versions. */
  simplified_for_analysis?: boolean;
  /** Faces in that decimated copy (null when the original was used). */
  analysis_triangle_count?: number | null;
}

export interface ThinWallResult {
  has_thin_walls: boolean;
  min_wall_thickness_mm: number;
  thin_wall_percentage: number;
  limit_mm: number;
  thin_regions: { location: [number, number, number]; measured_thickness_mm: number }[];
  /** Original mesh face indices underlying every thin sample -- for solid-highlight rendering. */
  thin_face_indices: number[];
}

export interface OverhangResult {
  overhang_percentage: number;
  threshold_angle_deg: number;
  overhang_face_centroids: [number, number, number][];
  /** Original mesh face indices of every qualifying overhanging face -- for solid-highlight rendering. */
  overhang_face_indices: number[];
}

export interface CavityResult {
  has_trapped_cavity: boolean;
  cavity_count: number;
  total_trapped_volume_mm3: number;
  cavities: { volume_mm3: number; centroid: [number, number, number] }[];
  /** TRUE total count -- narrow_openings below is capped for payload size. */
  narrow_opening_count: number;
  narrow_openings: { location: [number, number, number]; estimated_diameter_mm: number; estimated_depth_mm: number }[];
  /** Original mesh face indices incident to every narrow opening's rim -- for solid-highlight rendering. */
  narrow_opening_face_indices: number[];
}

export interface SharpCornerResult {
  has_sharp_corners: boolean;
  sharp_corner_percentage: number;
  /** TRUE total count -- corners below is capped for payload size. */
  corner_count: number;
  corners: { location: [number, number, number]; angle_deg: number; edge_count: number }[];
  /** Original mesh face indices touching every sharp concave edge -- for solid-highlight rendering. */
  corner_face_indices: number[];
}

export interface SupportRiskResult {
  has_bridge_risk: boolean;
  has_trapped_overhang: boolean;
  /** TRUE total counts -- the lists below are capped for payload size. */
  bridge_count: number;
  trapped_overhang_count: number;
  bridges: { location: [number, number, number]; span_mm: number; area_mm2: number }[];
  trapped_overhangs: { location: [number, number, number]; blocked_at_z_mm: number }[];
  /** Original mesh face indices -- for solid-highlight rendering. */
  bridge_face_indices: number[];
  trapped_overhang_face_indices: number[];
}

export interface WarpingRiskResult {
  has_warping_risk: boolean;
  largest_flat_base_area_mm2: number;
  safe_area_threshold_mm2: number;
  location: [number, number, number] | null;
  /** Original mesh face indices of the largest flat build-plate region -- for solid-highlight rendering. */
  face_indices: number[];
}

export interface BuildVolumeResult {
  fits: boolean;
  part_dimensions_mm: [number, number, number];
  bed_dimensions_mm: [number, number, number];
  fitting_rotation_deg: [number, number, number] | null;
}

export interface OrientationCandidate {
  rotation_x_deg: number;
  rotation_y_deg: number;
  rotation_z_deg: number;
  overhang_percentage: number;
  support_volume_mm3?: number;
  is_recommended: boolean;
}

export interface AutoOrientResult {
  original_overhang_percentage: number;
  best_orientation: OrientationCandidate;
  improvement_percent: number;
}

// ── Per-process result interfaces ─────────────────────────────────────────

export interface PowderEscapeResult {
  has_escape_risk: boolean;
  sealed_cavity_count: number;
  inadequate_opening_count: number;
  min_escape_hole_diameter_mm: number;
  at_risk_cavities: { volume_mm3: number; centroid: [number, number, number] }[];
  at_risk_openings: { location: [number, number, number]; estimated_diameter_mm: number; estimated_depth_mm: number }[];
}

export interface DrainHoleResult {
  has_drain_risk: boolean;
  sealed_cavity_count: number;
  single_opening_count: number;
  min_drain_diameter_mm: number;
  at_risk_cavities: { volume_mm3: number; centroid: [number, number, number] }[];
}

export interface CuppingRiskResult {
  has_cupping_risk: boolean;
  cupping_region_count: number;
  cupping_regions: { location: [number, number, number]; area_mm2: number }[];
}

export interface DFMReport {

  score: number;
  checks: CheckSummary[];
  mesh_integrity: MeshIntegrityResult;
  wall_thickness: ThinWallResult;
  overhang: OverhangResult;
  cavity: CavityResult;
  support_risk: SupportRiskResult;
  warping_risk: WarpingRiskResult;
  sharp_corners: SharpCornerResult;
  build_volume: BuildVolumeResult | null;
  auto_orient: AutoOrientResult | null;
  recommendations: string[];
  // Per-process fields — null for processes that don't use them
  powder_escape: PowderEscapeResult | null;
  drain_holes: DrainHoleResult | null;
  cupping_risk: CuppingRiskResult | null;
  process_family: string | null;
  fdm_approximation_note: string | null;
}

export interface AnalyzeParams {
  file: File;
  overhangThreshold?: number;
  thinWallLimit?: number;
  bedX?: number;
  bedY?: number;
  bedZ?: number;
  autoOrient?: boolean;
  /** e.g. 'pla', 'tpu', 'cf-nylon' — resolves material-specific thin-wall/
   * overhang thresholds server-side. Ignored per-field wherever an explicit
   * overhangThreshold/thinWallLimit is also given (explicit always wins). */
  materialKey?: string;
  /** The selected Material row's id. The backend picks the admin DFM rules
   * by it (as pricing does), since materials can share a slicer key. */
  materialId?: string;
  /** Score the pose-dependent checks (overhang/thin-wall/support-risk/
   * warping/build-volume) as if the mesh were rotated by this much first —
   * e.g. after the customer applies auto-orient's recommendation. Omit for
   * the as-uploaded pose (issue #176 — previously there was no way to ask
   * for anything else, so the score/markers stayed stuck on the original
   * pose even after the viewer visually rotated). */
  rotationXDeg?: number;
  rotationYDeg?: number;
  rotationZDeg?: number;
  /** e.g. 'fdm', 'sla', 'sls', 'mjf' — routes to the correct per-process
   * DFM checks. Defaults to 'fdm' if omitted (backward-compatible). */
  processFamily?: string;
}

export const analyzeDfm = async (params: AnalyzeParams): Promise<DFMReport> => {
  assertUploadable(params.file);
  const formData = new FormData();
  formData.append('file', params.file);
  if (params.materialKey) formData.append('materialKey', params.materialKey);
  if (params.materialId) formData.append('materialId', params.materialId);
  // Only fall back to the flat 45/0.4 defaults when no material was given --
  // otherwise let the backend resolve material-specific thresholds instead
  // of silently overriding them with these defaults on every call.
  if (params.overhangThreshold !== undefined || !params.materialKey) {
    formData.append('overhangThreshold', String(params.overhangThreshold ?? 45));
  }
  if (params.thinWallLimit !== undefined || !params.materialKey) {
    formData.append('thinWallLimit', String(params.thinWallLimit ?? 0.4));
  }
  formData.append('autoOrient', String(params.autoOrient ?? true));
  if (params.bedX) formData.append('bedX', String(params.bedX));
  if (params.bedY) formData.append('bedY', String(params.bedY));
  if (params.bedZ) formData.append('bedZ', String(params.bedZ));
  if (params.rotationXDeg) formData.append('rotationXDeg', String(params.rotationXDeg));
  if (params.rotationYDeg) formData.append('rotationYDeg', String(params.rotationYDeg));
  if (params.rotationZDeg) formData.append('rotationZDeg', String(params.rotationZDeg));
  if (params.processFamily) formData.append('processFamily', params.processFamily);

  const config = {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 120_000, // generous margin for large/complex meshes up to the 30 MB upload limit (lib/uploadLimits.ts)
  };
  formData.append('raw', 'true');
  const response = await axios.post<DFMReport>(`${BACKEND_URL}/api/dfm/analyze`, formData, config);
  return response.data;
};
