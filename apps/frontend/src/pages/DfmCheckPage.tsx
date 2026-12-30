import { useCallback, useEffect, useMemo, useRef, useState, lazy, Suspense } from 'react';
import {
  UploadCloud, Loader2, CheckCircle2, AlertTriangle, XCircle,
  RotateCcw, Sparkles,
} from 'lucide-react';
import { cn } from '@/lib/utils';
// ModelMarker/FaceHighlight/MARKER_KIND_COLORS/MARKER_KIND_LABELS are read
// from modelViewerTypes.ts (no three.js dependency) rather than
// ModelViewer.tsx itself, since these are used at module scope below —
// importing them from ModelViewer.tsx would force that whole module to be
// resolved eagerly regardless of the lazy() call just below.
import type { ModelMarker, FaceHighlight } from '@/components/quote/modelViewerTypes';
import { MARKER_KIND_COLORS, MARKER_KIND_LABELS } from '@/components/quote/modelViewerTypes';
import { analyzeDfm, type DFMReport, type Verdict } from '@/lib/dfmCheckerApi';
import { extractErrorMessage } from '@/lib/api';
import { FILE_TOO_LARGE_MESSAGE, MAX_UPLOAD_MB, isTooLarge } from '@/lib/uploadLimits';

// This is the public, unauthenticated /dfm-check tool — ModelViewer pulls in
// three.js/@react-three/fiber/@react-three/drei, so it's lazy-loaded
// (deferred until a file is actually picked, see the `{file && (...)}`
// block below) instead of shipping in this route's initial chunk.
const ModelViewer = lazy(() =>
  import('@/components/quote/ModelViewer').then((m) => ({ default: m.ModelViewer }))
);

import { PROCESS_FAMILIES } from '@/config/processFamilies';

// We print FDM only, so the public checker offers only FDM.
const PUBLIC_PROCESSES = PROCESS_FAMILIES.filter((f) => f.value === 'fdm');


const VERDICT_STYLES: Record<Verdict, { icon: any; color: string; bg: string }> = {
  pass: { icon: CheckCircle2, color: 'text-success', bg: 'bg-success/10' },
  warn: { icon: AlertTriangle, color: 'text-amber-700', bg: 'bg-amber-500/10' },
  fail: { icon: XCircle, color: 'text-destructive', bg: 'bg-destructive/10' },
};

function scoreColor(score: number): string {
  if (score >= 80) return 'text-success';
  if (score >= 30) return 'text-amber-700';
  return 'text-destructive';
}

// Keys match apps/dfm/material_thresholds.py's MATERIAL_THRESHOLDS table.
// "" (Generic) intentionally omits materialKey entirely, preserving the
// flat 2mm/45deg default this page has always used.
const MATERIAL_OPTIONS: { key: string; label: string }[] = [
  { key: '', label: 'Generic (2mm / 45°)' },
  { key: 'pla', label: 'PLA' },
  { key: 'abs', label: 'ABS' },
  { key: 'petg', label: 'PETG' },
  { key: 'asa', label: 'ASA' },
  { key: 'tpu', label: 'TPU' },
  { key: 'nylon', label: 'Nylon' },
  { key: 'cf-nylon', label: 'CF-Nylon' },
  { key: 'pc', label: 'Polycarbonate' },
];

// See the per-case comment on 'Trapped Cavities' below for why this exists.
const MAX_LABELED_MARKERS = 8;

/** Checks with a location payload we can plot on the model. "Build Volume"
 * has no per-region data, so clicking it is a no-op (handled by the caller). */
function getMarkersForCheck(report: DFMReport, checkName: string): ModelMarker[] | null {
  switch (checkName) {
    case 'Wall Thickness':
      // No per-point label: up to 20 thin-wall points often cluster tightly
      // (e.g. along a single thin rib/slot), and a label per dot becomes an
      // unreadable stack of overlapping boxes. The dots alone show location;
      // the aggregate min thickness is already shown in the check's detail text.
      return report.wall_thickness.thin_regions.map((r) => ({
        position: r.location, kind: 'thin-wall',
      }));
    case 'Overhang':
      return report.overhang.overhang_face_centroids.map((c) => ({ position: c, kind: 'overhang' }));
    case 'Trapped Cavities':
      // Labels are real DOM nodes (<Html>) drei re-projects every frame --
      // fine for a few, a genuine lag source past a few dozen (confirmed on
      // a real messy file: dozens of simultaneous "N mm³ trapped" labels
      // visibly stuttered while orbiting/zooming). Past MAX_LABELED_MARKERS,
      // keep only the (cheap, GPU-only) dots -- same reasoning Wall
      // Thickness's markers already use.
      return report.cavity.cavities.map((c) => ({
        position: c.centroid, kind: 'cavity',
        ...(report.cavity.cavities.length <= MAX_LABELED_MARKERS
          ? { label: `${c.volume_mm3.toFixed(1)} mm³ trapped` } : {}),
      }));
    case 'Cavity Access':
      return report.cavity.narrow_openings.map((o) => ({
        position: o.location, kind: 'narrow-opening',
        ...(report.cavity.narrow_openings.length <= MAX_LABELED_MARKERS
          ? { label: `${o.estimated_diameter_mm.toFixed(1)}mm ⌀ into ${o.estimated_depth_mm.toFixed(0)}mm cavity` } : {}),
      }));
    case 'Mesh Integrity':
      // Holes and degenerate faces are different defects (missing material vs.
      // bad triangle data) — tagged with distinct kinds so they render in
      // distinct colors instead of both showing as one generic "mesh-issue" dot.
      return [
        ...report.mesh_integrity.hole_locations.map((l) => ({ position: l, kind: 'hole' as const })),
        ...report.mesh_integrity.degenerate_face_locations.map((l) => ({ position: l, kind: 'degenerate-face' as const })),
      ];
    case 'Sharp Corners':
      return report.sharp_corners.corners.map((c) => ({
        position: c.location, kind: 'sharp-corner',
        ...(report.sharp_corners.corners.length <= MAX_LABELED_MARKERS
          ? { label: `${c.angle_deg.toFixed(0)}° corner` } : {}),
      }));
    case 'Bridge Span':
      return report.support_risk.bridges.map((b) => ({
        position: b.location, kind: 'bridge',
        ...(report.support_risk.bridges.length <= MAX_LABELED_MARKERS
          ? { label: `${b.span_mm.toFixed(0)}mm span` } : {}),
      }));
    case 'Trapped Overhang':
      return report.support_risk.trapped_overhangs.map((t) => ({
        position: t.location, kind: 'trapped-overhang',
        ...(report.support_risk.trapped_overhangs.length <= MAX_LABELED_MARKERS
          ? { label: `blocked at z=${t.blocked_at_z_mm.toFixed(0)}mm` } : {}),
      }));
    case 'Warping Risk':
      return report.warping_risk.location ? [{
        position: report.warping_risk.location, kind: 'warping-risk',
        label: `${report.warping_risk.largest_flat_base_area_mm2.toFixed(0)}mm² flat base`,
      }] : [];
    case 'Powder Escape':
      if (report.powder_escape) {
        return [
          ...report.powder_escape.at_risk_cavities.map((c) => ({
            position: c.centroid, kind: 'cavity' as const,
            label: `${c.volume_mm3.toFixed(1)} mm³ trapped`,
          })),
          ...report.powder_escape.at_risk_openings.map((o) => ({
            position: o.location, kind: 'narrow-opening' as const,
            label: `${o.estimated_diameter_mm.toFixed(1)}mm ⌀`,
          })),
        ];
      }
      return [];
    case 'Drain Holes':
      if (report.drain_holes) {
        return report.drain_holes.at_risk_cavities.map((c) => ({
            position: c.centroid, kind: 'cavity' as const,
            label: `${c.volume_mm3.toFixed(1)} mm³ trapped`,
        }));
      }
      return [];
    case 'Cupping Risk':
      if (report.cupping_risk) {
        return report.cupping_risk.cupping_regions.map((r) => ({
            position: r.location, kind: 'cavity' as const,
            label: `${r.area_mm2.toFixed(1)} mm² cupping`,
        }));
      }
      return [];
    default:
      return null;
  }
}

/** The real affected triangles for a check, painted solid onto the model
 * surface alongside the point markers above -- null for checks with no
 * face-level data (Wall Thickness's samples aren't tied to one face each in
 * a way worth solid-highlighting; Trapped Cavities/Build Volume have no
 * face indices at all; Mesh Integrity's holes are, definitionally, missing
 * geometry, so only its degenerate/non-manifold faces can be highlighted). */
function getFaceHighlightsForCheck(report: DFMReport, checkName: string): FaceHighlight[] | null {
  // `?? []` guards every field: a server running older code (schema drift
  // during a backend deploy) can omit these new face-index fields entirely,
  // arriving as undefined rather than an empty array -- fall back to "no
  // faces to highlight" instead of passing undefined further downstream.
  switch (checkName) {
    case 'Overhang':
      return [{ faceIndices: report.overhang.overhang_face_indices ?? [], color: MARKER_KIND_COLORS.overhang }];
    case 'Mesh Integrity':
      return [
        { faceIndices: report.mesh_integrity.degenerate_face_indices ?? [], color: MARKER_KIND_COLORS['degenerate-face'] },
        { faceIndices: report.mesh_integrity.non_manifold_face_indices ?? [], color: MARKER_KIND_COLORS.hole },
      ];
    case 'Sharp Corners':
      return [{ faceIndices: report.sharp_corners.corner_face_indices ?? [], color: MARKER_KIND_COLORS['sharp-corner'] }];
    case 'Bridge Span':
      return [{ faceIndices: report.support_risk.bridge_face_indices ?? [], color: MARKER_KIND_COLORS.bridge }];
    case 'Trapped Overhang':
      return [{ faceIndices: report.support_risk.trapped_overhang_face_indices ?? [], color: MARKER_KIND_COLORS['trapped-overhang'] }];
    case 'Warping Risk':
      return [{ faceIndices: report.warping_risk.face_indices ?? [], color: MARKER_KIND_COLORS['warping-risk'] }];
    case 'Cavity Access':
      return [{ faceIndices: report.cavity.narrow_opening_face_indices ?? [], color: MARKER_KIND_COLORS['narrow-opening'] }];
    default:
      return null;
  }
}

/** Which marker kinds actually appear for a given check — drives the legend
 * so it only shows colors that are actually on the model right now. */
function getKindsForCheck(checkName: string): NonNullable<ModelMarker['kind']>[] {
  switch (checkName) {
    case 'Wall Thickness': return ['thin-wall'];
    case 'Overhang': return ['overhang'];
    case 'Trapped Cavities': return ['cavity'];
    case 'Cavity Access': return ['narrow-opening'];
    case 'Mesh Integrity': return ['hole', 'degenerate-face'];
    case 'Sharp Corners': return ['sharp-corner'];
    case 'Bridge Span': return ['bridge'];
    case 'Trapped Overhang': return ['trapped-overhang'];
    case 'Warping Risk': return ['warping-risk'];
    case 'Powder Escape': return ['cavity', 'narrow-opening'];
    case 'Drain Holes': return ['cavity'];
    case 'Cupping Risk': return ['cavity'];
    default: return [];
  }
}

export default function DfmCheckPage() {
  const [file, setFile] = useState<File | null>(null);
  const [fileUrl, setFileUrl] = useState<string | null>(null);
  // originalReport: always the as-uploaded pose, fetched once per upload/
  // material change. rotatedReport: lazily fetched the first time
  // "Recommended" is clicked, re-scored at that exact pose (issue #176 —
  // previously this toggle only rotated the viewer, so the score/markers
  // kept describing originalReport's pose no matter which button was
  // selected). Both are cached so toggling back and forth after the first
  // click is instant, not a re-fetch every time.
  const [originalReport, setOriginalReport] = useState<DFMReport | null>(null);
  const [rotatedReport, setRotatedReport] = useState<DFMReport | null>(null);
  const [rescoring, setRescoring] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const [selectedCheck, setSelectedCheck] = useState<string | null>(null);
  const [materialKey, setMaterialKey] = useState('');
  const [processFamily, setProcessFamily] = useState('fdm');
  // Mirrors InlinePartCard.tsx's orientation UX (Apply Recommendation / Reset)
  // so this standalone tool doesn't silently rotate the model with no way to
  // see the as-uploaded pose or even notice a rotation happened — previously
  // the viewer just forced the recommended pose whenever improvement > 0,
  // with the recommendation itself buried as one text line at the bottom of
  // the Recommendations list, unlike the prominent, actionable orientation
  // card the customer portal shows. Defaults to true (recommended pose) to
  // keep this tool's existing default look for a fresh upload.
  const [showRecommendedPose, setShowRecommendedPose] = useState(true);
  const inputRef = useRef<HTMLInputElement>(null);

  const report = showRecommendedPose ? (rotatedReport ?? originalReport) : originalReport;

  const runAnalysis = useCallback(async (selected: File, material: string, process: string) => {
    if (!selected.name.toLowerCase().endsWith('.stl')) {
      setError('Only STL files are supported right now.');
      return;
    }
    if (isTooLarge(selected)) {
      setError(FILE_TOO_LARGE_MESSAGE);
      return;
    }
    setFile(selected);
    setFileUrl(URL.createObjectURL(selected));
    setOriginalReport(null);
    setRotatedReport(null); // a new file/material invalidates any cached rotated score
    setError(null);
    setSelectedCheck(null);
    setShowRecommendedPose(true);
    setLoading(true);
    try {
      // With no material selected, keep the explicit 2mm/45deg thresholds so
      // this public tool's verdict matches the customer portal's (which
      // passes the same values) — otherwise the same file could show as
      // printable here (this call's own default was 0.4mm) and flagged
      // there (2mm), which looks like the DFM engine disagreeing with
      // itself. With a material selected, let the backend resolve its
      // specific thresholds instead of overriding them with these defaults.
      const result = await analyzeDfm(
        material
          ? { file: selected, autoOrient: true, materialKey: material, processFamily: process }
          : { file: selected, autoOrient: true, thinWallLimit: 2, overhangThreshold: 45, processFamily: process }
      );
      setOriginalReport(result);
    } catch (err: any) {
      if (err?.response?.status === 429) {
        setError("You've hit the rate limit for this tool — try again in a minute.");
      } else {
        setError(extractErrorMessage(err, 'Analysis failed. Please try a different file.'));
      }
    } finally {
      setLoading(false);
    }
  }, []);

  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setDragActive(false);
    const dropped = e.dataTransfer.files?.[0];
    if (dropped) runAnalysis(dropped, materialKey, processFamily);
  }, [runAnalysis, materialKey, processFamily]);

  const handleFileSelect = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files?.[0];
    if (selected) runAnalysis(selected, materialKey, processFamily);
  }, [runAnalysis, materialKey, processFamily]);

  const handleMaterialChange = (newMaterial: string) => {
    setMaterialKey(newMaterial);
    // Re-run against the already-uploaded file so the report reflects the
    // newly-selected material's thresholds without a re-upload.
    if (file) runAnalysis(file, newMaterial, processFamily);
  };

  const handleProcessChange = (newProcess: string) => {
    setProcessFamily(newProcess);
    if (file) runAnalysis(file, materialKey, newProcess);
  };

  const reset = () => {
    setFile(null);
    setFileUrl(null);
    setOriginalReport(null);
    setRotatedReport(null);
    setError(null);
    setSelectedCheck(null);
    if (inputRef.current) inputRef.current.value = '';
  };

  // Memoised: ModelViewer rebuilds its full-mesh colour buffer whenever the
  // highlights array changes, so a fresh array each render meant a rebuild
  // each render.
  const markers = useMemo(
    () => (report && selectedCheck ? getMarkersForCheck(report, selectedCheck) ?? undefined : undefined),
    [report, selectedCheck],
  );
  // Over the engine's triangle limit, every check but Mesh Integrity ran on a
  // decimated copy, so their face indices don't match the uploaded STL's
  // triangles: painting them would colour the wrong faces. Mesh Integrity is
  // measured on the original mesh, so its faces are still right. Markers are
  // mm positions in the model's own frame, so they still land correctly.
  const indicesFromDecimatedCopy =
    !!report?.mesh_integrity?.simplified_for_analysis && selectedCheck !== 'Mesh Integrity';
  const checkHighlights = useMemo(
    () => (report && selectedCheck ? getFaceHighlightsForCheck(report, selectedCheck) : null),
    [report, selectedCheck],
  );
  const highlights = !indicesFromDecimatedCopy && checkHighlights ? checkHighlights : undefined;
  const highlightsHidden =
    indicesFromDecimatedCopy && !!checkHighlights?.some((g) => g.faceIndices?.length);
  const checksWithMarkers = useMemo(
    () => new Set(report ? report.checks.filter((c) => getMarkersForCheck(report, c.name) !== null).map((c) => c.name) : []),
    [report],
  );

  // Derived from originalReport specifically, not the currently-displayed
  // `report` (which may already BE the rotated one) — the recommendation
  // and its improvement% describe a search rooted at the as-uploaded pose;
  // re-deriving them from an already-rotated report would describe a
  // second, different candidate search from a different starting point,
  // which isn't what these two toggle buttons mean to the user.
  const hasBetterOrientation = !!(
    originalReport?.auto_orient?.best_orientation && originalReport.auto_orient.improvement_percent > 0
  );
  const recommendedRotationDeg: [number, number, number] | undefined = hasBetterOrientation
    ? [
        originalReport!.auto_orient!.best_orientation.rotation_x_deg,
        originalReport!.auto_orient!.best_orientation.rotation_y_deg,
        originalReport!.auto_orient!.best_orientation.rotation_z_deg,
      ]
    : undefined;

  // Re-scores at the recommended pose. Used both by the toggle button and
  // by the effect below (since showRecommendedPose defaults to true, a
  // fresh upload needs this to fire automatically too — otherwise the
  // viewer would show the rotated pose by default while the score/markers
  // still described the as-uploaded one, the exact bug this exists to fix,
  // just happening on first load instead of only after a manual toggle).
  // Cached in rotatedReport afterward, so switching back and forth is
  // instant, not a re-fetch on every click.
  const rescoreAtRecommendedPose = async (targetFile: File, targetMaterial: string, rotation: [number, number, number]) => {
    setRescoring(true);
    try {
      const result = await analyzeDfm(
        targetMaterial
          ? { file: targetFile, autoOrient: true, materialKey: targetMaterial, rotationXDeg: rotation[0], rotationYDeg: rotation[1], rotationZDeg: rotation[2], processFamily: processFamily }
          : { file: targetFile, autoOrient: true, thinWallLimit: 2, overhangThreshold: 45, rotationXDeg: rotation[0], rotationYDeg: rotation[1], rotationZDeg: rotation[2], processFamily: processFamily }
      );
      setRotatedReport(result);
    } catch (err: any) {
      setError(extractErrorMessage(err, 'Could not re-score the recommended orientation. Please try again.'));
      setShowRecommendedPose(false);
    } finally {
      setRescoring(false);
    }
  };

  useEffect(() => {
    if (showRecommendedPose && file && recommendedRotationDeg && !rotatedReport && !rescoring) {
      rescoreAtRecommendedPose(file, materialKey, recommendedRotationDeg);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showRecommendedPose, originalReport, recommendedRotationDeg, processFamily]);

  const handleShowRecommended = () => setShowRecommendedPose(true);

  return (
    <div className="force-light min-h-screen bg-background">
      <div className="max-w-5xl mx-auto px-6 py-12 space-y-8">
        <div className="text-center space-y-2">
          {/* Always the light-background logo variant, not BrandLogo's
              dark:-driven pair -- this page is force-light regardless of the
              visitor's OS theme (see the .force-light wrapper above), but
              dark: variants key off <html>'s .dark class, which we don't
              touch, so BrandLogo would still pick its dark-mode logo for a
              dark-mode OS and look wrong against this always-white page. */}
          <img
            src="/fracktal-logo.png"
            alt="Fracktal Works"
            className="h-8 w-auto object-contain mx-auto mb-1"
          />
          <div className="inline-flex items-center gap-2 text-primary text-sm font-medium">
            <Sparkles className="h-4 w-4" />
            Free printability check
          </div>
          <h1 className="text-3xl font-bold text-foreground">DFM Checker</h1>
          <p className="text-muted-foreground max-w-xl mx-auto">
            Upload an STL and get an instant Design-for-Manufacturing report — mesh
            integrity, overhangs, wall thickness, trapped cavities, and a suggested
            print orientation. No account needed.
          </p>
        </div>

        {!file && (
          <div className="max-w-sm mx-auto flex flex-col gap-3">
            <div className="flex items-center justify-center gap-2">
              <label htmlFor="family-select" className="text-sm text-muted-foreground shrink-0 w-24 text-right">Process:</label>
              <select
                id="family-select"
                value={processFamily}
                onChange={(e) => setProcessFamily(e.target.value)}
                className="input-field text-sm flex-1"
              >
                {PUBLIC_PROCESSES.map((f) => (
                  <option key={f.value} value={f.value}>{f.label}</option>
                ))}
              </select>
            </div>
            <div className="flex items-center justify-center gap-2">
              <label htmlFor="material-select" className="text-sm text-muted-foreground shrink-0 w-24 text-right">Material:</label>
              <select
                id="material-select"
                value={materialKey}
                onChange={(e) => setMaterialKey(e.target.value)}
                className="input-field text-sm flex-1"
              >
                {MATERIAL_OPTIONS.map((m) => (
                  <option key={m.key} value={m.key}>{m.label}</option>
                ))}
              </select>
            </div>
          </div>
        )}

        {!file && (
          <div
            onDragOver={(e) => { e.preventDefault(); setDragActive(true); }}
            onDragLeave={() => setDragActive(false)}
            onDrop={handleDrop}
            onClick={() => inputRef.current?.click()}
            className={cn(
              'card-industrial border-2 border-dashed rounded-xl p-16 text-center cursor-pointer transition-colors',
              dragActive ? 'border-primary bg-primary/5' : 'border-border hover:border-primary/50',
            )}
          >
            <UploadCloud className="h-12 w-12 mx-auto text-muted-foreground mb-4" />
            <p className="text-foreground font-medium">Drop an STL file here, or click to browse</p>
            <p className="text-sm text-muted-foreground mt-1">Max {MAX_UPLOAD_MB} MB · STL only</p>
            <input
              ref={inputRef}
              type="file"
              accept=".stl"
              className="hidden"
              onChange={handleFileSelect}
            />
          </div>
        )}

        {error && (
          <div className="rounded-lg border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm text-destructive flex items-center justify-between">
            <span>{error}</span>
            <button onClick={reset} className="text-xs underline">Try again</button>
          </div>
        )}

        {file && (
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="card-industrial overflow-hidden h-[400px]">
              <Suspense
                fallback={
                  <div className="flex h-full w-full items-center justify-center">
                    <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
                  </div>
                }
              >
                <ModelViewer
                  fileUrl={fileUrl || undefined}
                  fileName={file.name}
                  className="w-full h-full"
                  rotationDeg={showRecommendedPose ? recommendedRotationDeg : undefined}
                  markers={markers}
                  highlights={highlights}
                />
              </Suspense>
            </div>

            <div className="space-y-4">
              <div className="flex items-center justify-between gap-3">
                <p className="font-mono text-sm text-muted-foreground truncate">{file.name}</p>
                <button onClick={reset} className="btn-secondary text-sm shrink-0">
                  <RotateCcw className="h-3.5 w-3.5" />
                  New file
                </button>
              </div>
              <div className="flex flex-col gap-2">
                <div className="flex items-center gap-2">
                  <label htmlFor="family-select-loaded" className="text-xs text-muted-foreground shrink-0 w-16 text-right">Process:</label>
                  <select
                    id="family-select-loaded"
                    value={processFamily}
                    onChange={(e) => handleProcessChange(e.target.value)}
                    disabled={loading}
                    className="input-field text-xs py-1 flex-1"
                  >
                    {PUBLIC_PROCESSES.map((f) => (
                      <option key={f.value} value={f.value}>{f.label}</option>
                    ))}
                  </select>
                </div>
                <div className="flex items-center gap-2">
                  <label htmlFor="material-select-loaded" className="text-xs text-muted-foreground shrink-0 w-16 text-right">Material:</label>
                  <select
                    id="material-select-loaded"
                    value={materialKey}
                    onChange={(e) => handleMaterialChange(e.target.value)}
                    disabled={loading}
                    className="input-field text-xs py-1 flex-1"
                  >
                    {MATERIAL_OPTIONS.map((m) => (
                      <option key={m.key} value={m.key}>{m.label}</option>
                    ))}
                  </select>
                </div>
              </div>

              {loading && (
                <div className="card-industrial p-8 flex flex-col items-center gap-3 text-muted-foreground">
                  <Loader2 className="h-6 w-6 animate-spin" />
                  <p className="text-sm">Analyzing geometry…</p>
                </div>
              )}

              {report && (
                <>
                  <div className="card-industrial p-6 text-center">
                    <p className={cn('text-5xl font-bold', scoreColor(report.score))}>{report.score}</p>
                    <p className="text-sm text-muted-foreground mt-1">Printability score</p>
                  </div>

                  {hasBetterOrientation && (
                    <div className="card-industrial p-4 space-y-2.5 border-amber-500/30 bg-amber-500/5">
                      <div className="flex items-center justify-between gap-3">
                        <p className="text-sm font-semibold text-foreground">Print Orientation</p>
                        <span className="text-xs font-medium text-amber-700">
                          {report!.auto_orient!.improvement_percent.toFixed(0)}% less overhang if rotated
                        </span>
                      </div>
                      <p className="text-xs text-muted-foreground">
                        Recommended: rotate X={originalReport!.auto_orient!.best_orientation.rotation_x_deg}°,
                        {' '}Y={originalReport!.auto_orient!.best_orientation.rotation_y_deg}°,
                        {' '}Z={originalReport!.auto_orient!.best_orientation.rotation_z_deg}°
                      </p>
                      <div className="flex items-center gap-1.5 pt-0.5">
                        <button
                          type="button"
                          onClick={() => setShowRecommendedPose(false)}
                          disabled={rescoring}
                          className={cn(
                            'px-2.5 py-1 rounded text-xs font-medium transition-colors',
                            !showRecommendedPose ? 'bg-secondary text-foreground ring-1 ring-inset ring-border' : 'text-muted-foreground hover:text-foreground'
                          )}
                        >
                          As Uploaded
                        </button>
                        <button
                          type="button"
                          onClick={handleShowRecommended}
                          disabled={rescoring}
                          className={cn(
                            'px-2.5 py-1 rounded text-xs font-medium transition-colors inline-flex items-center gap-1.5',
                            showRecommendedPose ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:text-foreground'
                          )}
                        >
                          {rescoring && <Loader2 className="h-3 w-3 animate-spin" />}
                          Recommended
                        </button>
                      </div>
                      {rescoring && (
                        <p className="text-[11px] text-muted-foreground">Re-scoring at the recommended orientation…</p>
                      )}
                    </div>
                  )}

                  <div className="card-industrial divide-y divide-border overflow-hidden">
                    {report.checks.map((check) => {
                      const style = VERDICT_STYLES[check.verdict];
                      const Icon = style.icon;
                      const hasMarkers = checksWithMarkers.has(check.name);
                      const isSelected = selectedCheck === check.name;
                      const rowContent = (
                        <>
                          <div className={cn('flex h-8 w-8 items-center justify-center rounded-lg shrink-0', style.bg)}>
                            <Icon className={cn('h-4 w-4', style.color)} />
                          </div>
                          <div className="min-w-0">
                            <p className="font-medium text-foreground text-sm">{check.name}</p>
                            <p className="text-xs text-muted-foreground mt-0.5">{check.detail}</p>
                          </div>
                        </>
                      );
                      if (!hasMarkers) {
                        return (
                          <div key={check.name} className="flex items-start gap-3 p-4">
                            {rowContent}
                          </div>
                        );
                      }
                      return (
                        <button
                          key={check.name}
                          type="button"
                          onClick={() => setSelectedCheck((prev) => (prev === check.name ? null : check.name))}
                          className={cn(
                            'w-full flex items-start gap-3 p-4 text-left transition-colors hover:bg-secondary/50',
                            isSelected && 'bg-primary/5 ring-1 ring-inset ring-primary',
                          )}
                        >
                          {rowContent}
                        </button>
                      );
                    })}
                  </div>
                  {selectedCheck && (
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 px-1">
                      <p className="text-xs text-muted-foreground">
                        Highlighting <span className="font-medium text-foreground">{selectedCheck}</span> on the model — click the row again to clear.
                      </p>
                      {/* Legend: only the colors actually plotted for this check,
                          so the dots don't require remembering what each color
                          means from a prior session. */}
                      <div className="flex items-center gap-3">
                        {getKindsForCheck(selectedCheck).map((kind) => (
                          <div key={kind} className="flex items-center gap-1.5">
                            <span
                              className="h-2.5 w-2.5 rounded-full shrink-0"
                              style={{ backgroundColor: MARKER_KIND_COLORS[kind] }}
                            />
                            <span className="text-xs text-muted-foreground">{MARKER_KIND_LABELS[kind]}</span>
                          </div>
                        ))}
                      </div>
                      {highlightsHidden && (
                        <p className="w-full text-xs text-muted-foreground">
                          Highlights hidden: this model was simplified for analysis.
                        </p>
                      )}
                    </div>
                  )}

                  {report.recommendations.length > 0 && (
                    <div className="card-industrial p-4 space-y-2">
                      <h3 className="text-sm font-semibold text-foreground">Recommendations</h3>
                      <ul className="space-y-1.5">
                        {report.recommendations.map((rec, i) => (
                          <li key={i} className="text-sm text-muted-foreground">{rec}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
