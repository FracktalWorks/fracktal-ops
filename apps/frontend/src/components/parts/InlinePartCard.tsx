import { useRef, useState, useEffect, useMemo, lazy, Suspense } from 'react';
import { storedUrlOf } from '@/lib/storedUpload';
import { createPortal } from 'react-dom';
import { X, Loader2, ShoppingCart, Clock, Layers, Scale, Ruler, Sparkles, AlertCircle, AlertTriangle, Calculator, RefreshCw, ChevronLeft, ChevronRight, HelpCircle, Check, ChevronDown, Lock, Search, Eye, Zap, RotateCw, Activity } from 'lucide-react';
import type { SlicerData, InfillOption, PrecisionOption } from '@/types/customer';
// Lazy — ModelViewer pulls in three.js/@react-three/fiber/@react-three/drei,
// and this card lives in the primary public/customer upload flow
// (CustomerHomePage). It's only ever mounted inside the 3D-preview dialog
// below (opened on demand), so deferring the import until then keeps
// three.js out of the flow's initial chunk entirely.
const ModelViewer = lazy(() =>
  import('@/components/quote/ModelViewer').then((m) => ({ default: m.ModelViewer }))
);
const preloadModelViewer = () => import('@/components/quote/ModelViewer').catch(() => {});
import { DEFAULT_ORIENTATION_MODE, resolveRecommendedOrientation } from '@/lib/orientationUtils';
export { DEFAULT_ORIENTATION_MODE };
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog';
import {
  Dialog,
  DialogContent,
  DialogTrigger,
} from '@/components/ui/dialog';
import { cn } from '@/lib/utils';
import { ModelThumbnail } from './ModelThumbnail';
import { useAnimatedNumber } from '@/hooks/useAnimatedNumber';
import axios from 'axios';
import { uploadFiles, calculatePrice, extractErrorMessage, rotateAndSaveFile } from '@/lib/api';
import type { DFMAnalysisResult } from '@/lib/api';
import { analyzeDfm, type DFMReport } from '@/lib/dfmCheckerApi';
import { useCustomerAuthStore } from '@/store/authStore';
import { AuthModal } from '@/components/auth/AuthModal';
import { GetHelpModal } from '@/components/customer/GetHelpModal';
import type { PricingBreakdown, SlicerAnalysisResult } from '@/types';
import {
  APPLICATION_CATEGORIES,
  type ApplicationCategory,
  type SubApplication,
  type ProcessKey,
  PROCESS_LABELS,
  FDM_KEYS,
  getRecommendedProcesses,
} from '@/lib/applicationMapping';
import { getCleanModelUrl } from '@/lib/blobRegistry';
import { isUploadCancelled } from '@/lib/directUpload';
import { previewBlocked, useUploadConfigState } from '@/hooks/useUploadConfig';
import {
  DFM_REPORT_TOO_LARGE_MESSAGE,
  LARGE_FILE_MESSAGE,
  LARGE_FILE_PREVIEW_BYTES,
  isTooLargeForEngines,
  isTooLargeForOneRequest,
} from '@/lib/uploadLimits';
import { UploadProgressBar } from '@/components/upload/UploadProgressBar';
import { LargeFilePreview } from '@/components/upload/LargeFilePreview';
import { defaultMaterial } from '@/lib/defaultMaterial';
import { materialColors } from '@/lib/materialColors';
import {
  PROCESS_DEFINITIONS,
  type ProcessId,
  type ConfigStepKey,
  getProcessDefinition,
  getColorsForProcess,
  getStepsForProcess,
  isFDMProcess,
} from '@/lib/processConfig';
// NOTE: pricing comes from the server (@/lib/api calculatePrice) — the local
// '@/lib/pricingEngine' client-side calculator must not be used for customer
// prices (no margin/machine rates there; server engine is the source of truth).

export interface InlinePartCardProps {
  id: string;
  name: string;
  thumbnailUrl?: string;
  fileUrl?: string;
  rawFile?: File;
  /** The file's size when rawFile isn't in memory (a reloaded part). */
  fileSizeBytes?: number;
  status: 'analyzing' | 'ready' | 'error' | 'needs_recalculation';
  boundingBox?: [number, number, number];
  volumeMm3?: number;
  isManifold?: boolean;
  triangleCount?: number;
  slicer?: SlicerData;
  dfm?: DFMAnalysisResult;

  // Configuration
  materialId: string;
  materialName: string;
  materials: Array<{ id: string; name: string; pricePerGram: number; density?: number; slicerMaterialKey?: string; family?: string; colors?: string[] | null }>;
  color: string;
  colors: string[];
  infillPercent: number;
  infillOptionId?: string | null;
  infillOptions?: InfillOption[];
  precisionId: string;
  precisionOptionId?: string | null;
  precisionOptions?: PrecisionOption[];
  quantity: number;

  // Process / application (from store)
  processes: Array<{ id: string; name: string }>;
  applicationCategoryId: string | null;
  subApplicationId: string | null;
  selectedProcessKey: string | null;

  // Persisted orientation — re-hydrated on remount so the "Applied ✓"
  // badge survives navigation without re-computing from DFM data.
  rotationXDeg?: number;
  rotationYDeg?: number;
  rotationZDeg?: number;

  // Pricing (may come from store)
  unitPrice?: number;
  totalPrice?: number;
  /** Last price of this part before a change made it stale (#343). Shown
   *  as "previous price", never as the current, orderable one. */
  previousTotalPrice?: number;
  projectStatus?: 'configuring' | 'needs_help' | 'in_review' | 'quoted' | 'ordered';
  isHelpRequested?: boolean;

  // Callbacks
  onRemove: () => void;
  onConfigChange: (config: {
    materialId?: string;
    color?: string;
    infillPercent?: number;
    infillOptionId?: string | null;
    precisionId?: string;
    precisionOptionId?: string | null;
    quantity?: number;
    applicationCategoryId?: string | null;
    subApplicationId?: string | null;
    selectedProcessKey?: string | null;
    rotationXDeg?: number;
    rotationYDeg?: number;
    rotationZDeg?: number;
  }, options?: {
    /** Skip the caller's own store-level price recalculation for this
     * config write — set by the orientation apply/revert handlers below,
     * which already trigger a full, real recalculation themselves (via
     * handleCalculate, once appliedOrientation settles) immediately after.
     * Without this, applying/reverting an orientation fired two separate
     * real /pricing/calculate requests for one click: the caller's own
     * recalc from this callback, plus handleCalculate's. */
    skipRecalc?: boolean;
  }) => void;
  // quoteLineId was missing from this signature entirely — this component's
  // OWN "Calculate"/"Recalculate" button (the primary path a real customer
  // uses) got a real quoteLineId back from the backend, showed a fully
  // "complete" price in its own local state, but never reported that id
  // upward — so the shared job store's pricing.quoteLineId stayed
  // permanently undefined for any item priced this way, and "Get Quote for
  // Entire Project" blocked forever with "Cannot place order yet" even
  // though the card itself looked ready. Found live 2026-08-11 by
  // reproducing the exact reported flow end-to-end: the individual card
  // showed a real ₹ price while the project-level guard still fired.
  // handlePriceCalculated (CustomerHomePage.tsx) already had a quoteLineId
  // parameter ready to receive this — nobody had wired either end of the
  // call to actually send it.
  //
  // dfmVerdict/dfmScore: same shape of gap, found the same way. The
  // project-level "Get Quote for Entire Project" DFM gate (the button
  // actually wired to a real network call — this component's own
  // onPlaceOrder is a no-op) was still reading the stale upload-time
  // `file.dfm.printability_score` because the real, material-aware verdict
  // this Calculate call produces (pricing.dfmVerdict/dfmScore, from
  // /pricing/calculate) had nowhere to go — added here so it reaches the
  // store the same way quoteLineId now does.
  onPriceCalculated?: (unitPrice: number, totalPrice: number, slicerData?: any, dfmData?: any, geometryData?: any, quoteLineId?: string, dfmVerdict?: string, dfmScore?: number, dfmReasons?: string[]) => void;
  /** Calculate failed. needsEngineer = the server refused this geometry
   * (HTTP 422, e.g. a mesh too complex to slice): the part can't be priced
   * automatically, so the page routes it to engineering review (#343). */
  onPriceFailed?: (reason: string, needsEngineer: boolean) => void;
  /** Fires after a real slice so the store can persist file.slicer (repricing on config change needs it) */
  onSlicerAnalyzed?: (slicer: SlicerData) => void;
  /** Called with the persistent Supabase URL once the file has been uploaded */
  onFileUploaded?: (url: string) => void;
  /** Place Order — navigate to checkout/orders */
  onPlaceOrder: () => void;
  isConfirmLoading?: boolean;
  /** Get Help — save to projects page and notify team */
  onGetHelp: (description?: string) => void | Promise<void>;
  isHelpLoading?: boolean;
  /** Hide the card's own Confirm/Get Help footer: the page acts once for the
   * whole project instead (#343). */
  hideOrderActions?: boolean;
  onCalculate?: () => void;
  show3D?: boolean;
  onShow3DChange?: (show: boolean) => void;
  onRetry?: () => void;
  isSelectedForBulk?: boolean;
  onSelectForBulk?: (selected: boolean) => void;
  /**
   * Fires when the "Optimise Model" bake succeeds with the new uploadedFileId.
   * The parent (job store / CustomerHomePage) must swap its uploadedFileId for
   * the returned one so subsequent pricing calls slice the pre-rotated mesh.
   * If omitted the bake still runs but the parent won't track the new ID.
   */
  onFileIdChange?: (newUploadedFileId: string, originalFileId: string, newFileUrl: string) => void;
}

// ── Which selection step we're on ──────────────────────────────────
type SelectionStep = 'category' | 'subapp' | 'process' | 'done';

// Plain-language reasons for the server's DFM rule checks (dfm_policy.py), for
// rules that carry no message of their own.
const DFM_CHECK_REASONS: Record<string, string> = {
  manifold: 'The mesh has holes or broken edges (not watertight)',
  oversize: 'Larger than our printers can build in one piece',
  overhang: 'Large overhangs that need heavy support',
  support_burn: 'Supports would be hard to remove cleanly',
  trapped_volume: 'Enclosed hollow pockets that would trap material',
  thin_wall: 'Walls thinner than this material can print reliably',
  powder_escape: 'Hollow areas with no way for powder to escape',
};

/** A printability check, in words a customer can act on (never the raw check key). */
export function checkReason(v: { message?: string | null; check?: string | null }): string {
  return v.message || DFM_CHECK_REASONS[v.check ?? ''] || 'Flagged by a printability check';
}

export function InlinePartCard({
  id,
  name,
  thumbnailUrl,
  fileUrl,
  rawFile,
  fileSizeBytes,
  status,
  boundingBox,
  volumeMm3,
  isManifold,
  triangleCount,
  slicer,
  dfm,
  materialId,
  materialName,
  materials,
  color,
  colors,
  infillPercent,
  infillOptionId,
  infillOptions,
  precisionId,
  precisionOptionId,
  precisionOptions,
  quantity,
  processes,
  applicationCategoryId,
  subApplicationId,
  selectedProcessKey,
  rotationXDeg: propRotationXDeg,
  rotationYDeg: propRotationYDeg,
  rotationZDeg: propRotationZDeg,
  unitPrice: propUnitPrice,
  totalPrice: propTotalPrice,
  previousTotalPrice,
  projectStatus,
  isHelpRequested: propIsHelpRequested,
  onRemove,
  onConfigChange,
  onPriceCalculated,
  onSlicerAnalyzed,
  onFileUploaded,
  onPlaceOrder,
  isConfirmLoading = false,
  onGetHelp,
  isHelpLoading,
  hideOrderActions = false,
  onPriceFailed,
  onCalculate,
  show3D,
  onShow3DChange,
  onRetry,
  isSelectedForBulk,
  onSelectForBulk,
  onFileIdChange,
}: InlinePartCardProps) {
  const [isHovered, setIsHovered] = useState(false);
  const cardRef = useRef<HTMLDivElement>(null);
  // Tracks an active pointer drag inside the 3D viewer so the modal's
  // outside-click guard can tell "user is orbiting the model" apart from
  // "user actually clicked outside" — without this, dragging the camera
  // past the dialog's edge mid-orbit closed the modal.
  const isInteractingViewerRef = useRef(false);
  const [collapsedChecks, setCollapsedChecks] = useState<Record<string, boolean>>({});
  const [isDfmReportExpanded, setIsDfmReportExpanded] = useState(false);
  const [isRecommendationsExpanded, setIsRecommendationsExpanded] = useState(true);
  const [isPriceBreakdownExpanded, setIsPriceBreakdownExpanded] = useState(false);

  // ── Large files (direct uploads, up to 300 MB) ─────────────────
  const { config: uploadConfig, loaded: uploadConfigLoaded } = useUploadConfigState();
  // A reloaded part has no File: its size is the server's (fileSizeBytes).
  const partSizeBytes = rawFile?.size || fileSizeBytes || 0;
  const hasStoredUrl = Boolean(storedUrlOf(fileUrl, thumbnailUrl));
  // Stored, size unknown, direct uploads on: it could be a 300 MB file.
  const sizeUnknownStored = !partSizeBytes && hasStoredUrl && uploadConfig.directUploadEnabled;
  // At or over the backend's auto-price limit (50 MB): not sliced or
  // DFM-checked, priced by our team.
  const tooLargeForEngines = isTooLargeForEngines(partSizeBytes, uploadConfig);
  // Over the single-request cap: priced from the stored copy only (the
  // server's slicer and DFM read it there), never sent from this browser.
  const tooLargeForOneRequest = isTooLargeForOneRequest(partSizeBytes);
  // Not loaded into the browser's 3D viewer or thumbnail.
  const tooLargeForPreview = previewBlocked({
    sizeBytes: partSizeBytes,
    storedUrl: hasStoredUrl && !rawFile,
    config: uploadConfig,
    configLoaded: uploadConfigLoaded,
    previewLimitBytes: LARGE_FILE_PREVIEW_BYTES,
  });
  const [uploadProgress, setUploadProgress] = useState<{ percent: number; loaded: number; total: number } | null>(null);
  const uploadAbortRef = useRef<AbortController | null>(null);
  const [serverBoundingBox, setServerBoundingBox] = useState<[number, number, number] | null>(null);

  // ── Real pricing state ──────────────────────────────────────────
  const [isCalculating, setIsCalculating] = useState(false);
  const [calcError, setCalcError] = useState<string | null>(null);
  const [calcResult, setCalcResult] = useState<PricingBreakdown | null>(null);
  const [slicerResult, setSlicerResult] = useState<SlicerAnalysisResult | null>(null);
  // "Optimise Model" bake state — separate from isCalculating so the bake
  // spinner doesn't conflict with the price-calculate spinner.
  const [isBakingRotation, setIsBakingRotation] = useState(false);
  const [bakeError, setBakeError] = useState<string | null>(null);
  // Confirm dialog — shown before the actual slicer call so the customer
  // can review and lock the config. Only the Confirm button fires handleCalculate.
  const [showConfirmDialog, setShowConfirmDialog] = useState(false);
  // True once a real calculation has succeeded at least once — gates
  // orientation-triggered auto-recalculation (below) so it never fires
  // before the customer has finished the wizard (Calculate is disabled
  // until then, so calling handleCalculate before this would either
  // no-op against incomplete config or throw). Deliberately a ref, not
  // state derived from calcResult: applying/reverting an orientation
  // nulls calcResult immediately for UI feedback, and a ref survives
  // that without racing the same render.
  const hasCalculatedOnceRef = useRef(false);
  // The inputs this card's calcResult was priced with. Any later change to
  // them makes it stale, like the store does for its copy (#343).
  const priceSignature = JSON.stringify([materialId, color, infillPercent, precisionOptionId, quantity, selectedProcessKey]);
  const pricedSignatureRef = useRef<string | null>(null);
  useEffect(() => {
    if (!calcResult) {
      pricedSignatureRef.current = null;
    } else if (pricedSignatureRef.current === null) {
      pricedSignatureRef.current = priceSignature;
    } else if (pricedSignatureRef.current !== priceSignature) {
      setCalcResult(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs on result or input changes only
  }, [calcResult, priceSignature]);
  // In-flight guard for handleCalculate — a plain ref (not `isCalculating`
  // state) so it's read/written synchronously and can't race a caller that
  // fires twice in the same tick (e.g. a rapid double-click on "Apply
  // Recommendation"/"Reset" before React has re-rendered with
  // isCalculating=true). See handleCalculate below.
  const isCalculatingRef = useRef(false);
  const lastDfmMaterialIdRef = useRef<string | null>(null);
  const localDfm = dfm;

  // ── Auth & Help Modal state for guest flow ──────────────────────
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [authModalTitle, setAuthModalTitle] = useState('');
  const [authModalDescription, setAuthModalDescription] = useState('');
  const [isHelpModalOpen, setIsHelpModalOpen] = useState(false);
  const [isHelpRequested, setIsHelpRequested] = useState(false);
  const pendingActionRef = useRef<(() => void) | null>(null);

  const handleCalculateClick = () => { 
    const isAuthenticated = useCustomerAuthStore.getState().isAuthenticated;
    if (!isAuthenticated) {
      setAuthModalTitle('Sign in to see the price');
      setAuthModalDescription('Please sign in or create an account to calculate the price for your STL file. Your selected configuration options will be preserved.');
      pendingActionRef.current = () => handleCalculate();
      setIsAuthModalOpen(true);
      return;
    }
    handleCalculate();
  };

  const handleGetHelpClick = () => {
    const isAuthenticated = useCustomerAuthStore.getState().isAuthenticated;
    if (!isAuthenticated) {
      setAuthModalTitle('Sign in to ask an engineer');
      setAuthModalDescription('A guest user cannot raise a support request. Please sign in or create an account to submit your request.');
      pendingActionRef.current = () => setIsHelpModalOpen(true);
      setIsAuthModalOpen(true);
      return;
    }
    setIsHelpModalOpen(true);
  };

  const handleAuthSuccess = () => {
    if (pendingActionRef.current) {
      const action = pendingActionRef.current;
      pendingActionRef.current = null;
      setTimeout(() => action(), 100);
    }
  };

  // ── Full DFM Report (apps/dfm's raw report, incl. cavity/build-volume) —
  // visible, optional, does NOT affect pricing/DfmRule actions. Deliberately
  // opt-in (not fetched automatically) since it's an extra call the customer
  // doesn't need by default — the DFM Analysis panel above already covers
  // the essentials via analyzeDFM()'s legacy-shaped, backend-routed call.
  const [dfmV2Requested, setDfmV2Requested] = useState(false);
  const [dfmV2Loading, setDfmV2Loading] = useState(false);
  const [dfmV2Report, setDfmV2Report] = useState<DFMReport | null>(null);
  const [dfmV2Error, setDfmV2Error] = useState<string | null>(null);

  // DFM<30 lead-routing rule (see projects.py's DFM_LEAD_THRESHOLD): a part
  // this weak isn't auto-quotable, so Get Help is promoted instead (this no
  // longer gates Confirm itself — see the Confirm button below, which now
  // gates only on the real, material-aware Calculate-time `calcResult.
  // dfmVerdict`). No gate at all above 30 (per Pavan, 2026-08-04) — no
  // surcharge/auto-quote-with-charges tier, just a hard block below 30.
  //
  // Score source, in priority order:
  //  1. `dfmV2Report.score` — apps/dfm's own 0-100 score, already on the
  //     same scale. This report is fetched with the real, resolved
  //     materialKey (see runFullDfmReport below) and — critically — is
  //     RE-FETCHED the moment the customer finishes the material wizard
  //     step (the effect below this state block), so it reflects their
  //     actual material choice, not whatever `materialId` happened to
  //     default to at mount.
  //  2. `localDfm.printability_score` — the upload-time badge from the
  //     backend-mediated call in `dfm`, computed ONCE at upload time,
  //     before any material was selected, against generic 45°/2mm
  //     thresholds, and never refreshed. Used only until (1) resolves.
  // printability_score is 0.0-1.0 (legacy shape) — scaled to the same 0-100
  // int the internal Projects UI and server-side force rule use.
  const dfmScore = dfmV2Report ? dfmV2Report.score : undefined;
  const isDfmFail = dfmScore !== undefined && dfmScore < 30;
  // Gate the pre-Calculate red banner on the material-aware dfmV2Report score
  // only — NOT on the stale upload-time localDfm badge (computed once before
  // any material is selected, against generic 45°/2mm thresholds, never
  // refreshed). If dfmV2Report isn't loaded yet (pre-material-selection),
  // this stays false and no premature warning is shown.
  const isDfmPreCalcFail = dfmV2Report !== null && dfmV2Report !== undefined && dfmV2Report.score < 30 && !calcResult;

  // ── C1 DFM Orientation UX State ──────────────────────────────────────────
  const [orientationMode, setOrientationMode] = useState<'auto' | 'manual'>(DEFAULT_ORIENTATION_MODE);
  // Re-hydrate from persisted config so the badge survives remount
  const initialOrientation = useMemo<[number, number, number] | null>(() => {
    if (propRotationXDeg || propRotationYDeg || propRotationZDeg) {
      return [propRotationXDeg ?? 0, propRotationYDeg ?? 0, propRotationZDeg ?? 0];
    }
    return null;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []); // Empty deps — compute only on initial mount
  const [appliedOrientation, setAppliedOrientation] = useState<[number, number, number] | null>(initialOrientation);

  const bestOrientSource = dfmV2Report?.auto_orient ?? localDfm?.auto_orient;
  const recommendedOrientation: [number, number, number] | null = useMemo(() => {
    return resolveRecommendedOrientation(bestOrientSource);
  }, [bestOrientSource]);

  const hasAutoSelectedOrientationRef = useRef(false);
  // Mode A (auto-apply) effect
  useEffect(() => {
    if (recommendedOrientation && orientationMode === 'auto' && !appliedOrientation && !hasAutoSelectedOrientationRef.current) {
      hasAutoSelectedOrientationRef.current = true;
      setAppliedOrientation(recommendedOrientation);
      // Same persistence as handleApplyOrientation below — this effect
      // sets the local state directly rather than calling that handler,
      // so it needs its own copy of the config write. skipRecalc: true —
      // the appliedOrientation-watching effect right below fires a full,
      // real handleCalculate() once this state settles; letting the
      // caller's own store-level recalc run here too would be a second,
      // redundant real /pricing/calculate request whose result gets
      // overwritten a moment later anyway (see the prop doc above).
      onConfigChange({
        rotationXDeg: recommendedOrientation[0],
        rotationYDeg: recommendedOrientation[1],
        rotationZDeg: recommendedOrientation[2],
      }, { skipRecalc: true });
      setCalcResult(null); // Mark price for re-calculation/re-slicing
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recommendedOrientation, orientationMode]);

  // Previously, applying/reverting an orientation only invalidated the
  // stale price (setCalcResult(null)) and left the customer to notice
  // the button had relabeled itself "Recalculate" and click it — so
  // "Applied ✓" appeared to mean "reflected in your price" when nothing
  // had actually been re-sliced yet. Auto-recalculates instead, but only
  // once the customer has already gotten a real price at least once
  // (hasCalculatedOnceRef) — before that, Calculate is still disabled
  // pending wizard completion, and calling it here would misfire against
  // an incomplete config. Runs for both directions: applying a new
  // orientation and reverting back to as-uploaded both need a fresh slice.
  // This is the ONE real recalculation an apply/revert click should
  // trigger; handleCalculate itself guards against overlapping in-flight
  // calls (isCalculatingRef), and the onConfigChange calls below pass
  // skipRecalc so they don't also fire the store's own pricing call.
  // Orientation auto-recalculate commented out (2026-09-10) — no DFM↔slicer
  // bridge is implemented yet; wiring auto-orient directly into handleCalculate
  // without a defined integration plan would silently fire an uncontrolled
  // slicer-service call outside the Confirm dialog flow. Restore when the
  // DFM↔pricing bridge is designed and the Confirm flow can accommodate it.
  //
  useEffect(() => {
    if (hasCalculatedOnceRef.current && !isCalculatingRef.current) {
      void handleCalculate();
    }
    // handleCalculate intentionally uses latest component state.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [appliedOrientation]);

  const handleApplyOrientation = (orient?: [number, number, number]) => {
    const target = orient ?? recommendedOrientation;
    if (!target) return;
    setAppliedOrientation(target);
    // Persisted into the shared job-item config, not just this component's
    // local state — customerJobStore.ts's calculateRealPricing() (fired by
    // every OTHER config change: material/infill/precision/quantity) reads
    // it from here now too, so a rotation applied once survives whatever
    // the customer touches next instead of silently reverting to the
    // as-uploaded pose on the next unrelated recalculation. Called ONCE
    // (this used to call onConfigChange a second time with identical
    // args — copy-paste — which combined with the store-level recalc
    // triggered by each call, plus the appliedOrientation effect above's
    // own handleCalculate(), meant a single click could fire three real
    // /pricing/calculate requests. skipRecalc: true — see that effect.
    onConfigChange({ rotationXDeg: target[0], rotationYDeg: target[1], rotationZDeg: target[2] }, { skipRecalc: true });
    setCalcResult(null); // Mark price for re-calculation/re-slicing
  };

  const handleRevertOrientation = () => {
    setAppliedOrientation(null);
    // Called ONCE — see the de-duplication note in handleApplyOrientation
    // above; the same copy-paste duplicate existed here too.
    onConfigChange({ rotationXDeg: undefined, rotationYDeg: undefined, rotationZDeg: undefined }, { skipRecalc: true });
    setCalcResult(null); // Mark price for re-calculation/re-slicing
  };

  // ── "Optimise Model" handler ──────────────────────────────────────────────
  // Bakes the DFM auto-orient rotation into the STL mesh server-side.
  // On success: swaps uploadedFileId via onFileIdChange, resets rotation
  // degrees to 0 (already baked), and marks price for re-calculation.
  // No extra DFM or slicer calls are made here — the user will trigger
  // Confirm → single slicer call when they're ready.
  const handleOptimiseModel = async () => {
    if (!recommendedOrientation || isBakingRotation) return;
    const [rx, ry, rz] = recommendedOrientation;

    // The backend needs the stored file's path/key, not the local job item UUID.
    // fileUrl (Supabase-persisted) is the source of truth once the file has been
    // uploaded; thumbnailUrl is the fallback (same URL, different prop).
    // Strip any query params (e.g. Supabase signed-URL tokens) so the backend
    // receives a clean storage path it can resolve via StorageService.
    const rawUrl = fileUrl || thumbnailUrl || '';
    if (!rawUrl || rawUrl.startsWith('blob:')) {
      setBakeError('Calculate the price first, then optimize the orientation.');
      return;
    }
    // The rotate endpoint identifies the file by its link. It used to take
    // `id` here, which is this browser's own item id, never a database id --
    // so Optimise Model always failed with 404 (H1, 2026-10-22).
    const fileId = id;
    setBakeError(null);
    setIsBakingRotation(true);
    try {
      const result = await rotateAndSaveFile({
        fileUrl: rawUrl,
        rotationXDeg: rx,
        rotationYDeg: ry,
        rotationZDeg: rz,
      });
      // Swap file ID in the parent store so future pricing calls use the
      // pre-rotated mesh.
      onFileIdChange?.(result.uploadedFileId, fileId, result.fileUrl);
      // Reset rotation to 0 — the baked mesh is already oriented correctly.
      setAppliedOrientation([0, 0, 0]);
      onConfigChange(
        { rotationXDeg: undefined, rotationYDeg: undefined, rotationZDeg: undefined },
        { skipRecalc: true }
      );
      // Mark price as stale so the user recalculates with the new file.
      setCalcResult(null);
    } catch (err: any) {
      setBakeError(extractErrorMessage(err, "Couldn't optimize the model. Try again."));
    } finally {
      setIsBakingRotation(false);
    }
  };

  const runFullDfmReport = async () => {
    if (!rawFile) return;
    if (tooLargeForEngines) {
      // Not checked automatically: the part goes to manual review.
      setDfmV2Requested(true);
      setDfmV2Error(LARGE_FILE_MESSAGE);
      return;
    }
    if (tooLargeForOneRequest) {
      // This report sends the bytes in one request, which Cloud Run would
      // refuse (413). Calculate still runs the check on the stored copy.
      setDfmV2Requested(true);
      setDfmV2Error(DFM_REPORT_TOO_LARGE_MESSAGE);
      return;
    }
    setDfmV2Requested(true);
    setDfmV2Loading(true);
    setDfmV2Error(null);
    try {
      // Pass the customer's actually-selected material so this on-demand
      // detailed report resolves real per-material thresholds
      // (apps/dfm/material_thresholds.py) instead of the generic 2mm/45°
      // default it was silently stuck on before (CLAUDE.md backlog #22).
      // Deliberate trade-off, not an oversight: the quick DFM score shown
      // elsewhere on this card is computed once at upload time, before any
      // material is selected, and doesn't re-run when material changes
      // (that's a separate, bigger gap — no re-analysis-on-change plumbing
      // exists yet) — so this Full Report can now show a genuinely more
      // accurate, material-specific number than the quick score above it.
      // analyzeDfm() only sends an explicit threshold when materialKey is
      // absent, so passing materialKey and omitting thinWallLimit/
      // overhangThreshold here is what actually turns the resolution on —
      // passing both would just make materialKey a no-op.
      // Real slicer key, not the display name — same fix as the slice call
      // below; apps/dfm's material_thresholds.py normalizes the same way
      // and expects "cf-nylon", not "Carbon Fiber".
      // appliedOrientation (issue #176): previously this call always scored
      // the as-uploaded pose even after the customer applied a rotation —
      // the real slice re-ran (handleCalculate, below) but the DFM score/
      // markers on this card kept describing the ORIGINAL pose. Passing it
      // through here, and re-running this call whenever it changes (see
      // the effect below), keeps what's on screen matching what was
      // actually scored.
      const report = await analyzeDfm({
        file: rawFile, autoOrient: true, materialKey: selectedMaterial?.slicerMaterialKey ?? selectedMaterial?.name,
        // The id picks this material's admin DFM rules, as pricing does.
        materialId: selectedMaterial?.id,
        rotationXDeg: appliedOrientation?.[0], rotationYDeg: appliedOrientation?.[1], rotationZDeg: appliedOrientation?.[2],
        processFamily: selectedProcessId || 'fdm',
      });
      if (report.auto_orient) {
        const best = report.auto_orient.best_orientation;
        const hasMeaningfulRotation = best.rotation_x_deg !== 0 || best.rotation_y_deg !== 0 || best.rotation_z_deg !== 0;

        if (report.auto_orient.improvement_percent > 5 || hasMeaningfulRotation) {
          report.checks.push({
            name: 'Auto Orientation',
            verdict: 'warn',
            detail: `A different orientation is recommended to optimize printability. Action: Consider rotating the model to X: ${best.rotation_x_deg}°, Y: ${best.rotation_y_deg}°.`
          });
        } else {
          report.checks.push({
            name: 'Auto Orientation',
            verdict: 'pass',
            detail: 'Current orientation is optimal. Auto-orientation is not needed.'
          });
        }
      }

      setDfmV2Report(report);
      lastDfmMaterialIdRef.current = materialId;
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      if (err?.response?.status === 422 && detail?.code === 'DFM_TRIANGLE_LIMIT') {
        const count = typeof detail.triangleCount === 'number' ? ` (${detail.triangleCount.toLocaleString()} triangles)` : '';
        setDfmV2Error(`Too detailed for automatic checks${count}. This model needs a manual review.`);
      } else {
        setDfmV2Error(extractErrorMessage(err, "We couldn't run the printability check. Try again."));
      }
    } finally {
      setDfmV2Loading(false);
    }
  };

  // No DFM run when the file is dropped (#340): no process or material is
  // chosen yet, so it could only score against generic thresholds and was
  // always superseded. The first run happens when the customer leaves the
  // material step (effect below).

  // Re-score the DFM report when orientation is applied/reverted (issue
  // #176) — mirrors the material-change re-check effect further down.
  // Only fires once an initial report already exists (dfmV2Requested),
  // and skips firing on the very first orientation set — that first
  // report fetch above already reads appliedOrientation directly, so
  // re-running here too would just be a redundant duplicate of the same
  // request racing it.
  const prevAppliedOrientationRef = useRef(appliedOrientation);
  useEffect(() => {
    const changed = prevAppliedOrientationRef.current !== appliedOrientation
      && JSON.stringify(prevAppliedOrientationRef.current) !== JSON.stringify(appliedOrientation);
    prevAppliedOrientationRef.current = appliedOrientation;
    if (changed && dfmV2Requested && !dfmV2Loading) {
      runFullDfmReport();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [appliedOrientation]);

  // ── Application selection local state ─────────────────────────
  const deriveStep = (): SelectionStep => {
    return 'done';
  };
  const [localStep, setLocalStep] = useState<SelectionStep>(deriveStep);

  // Local temporary selections
  const [tempCategoryId, setTempCategoryId] = useState<string | null>(applicationCategoryId);
  const [tempSubAppId, setTempSubAppId] = useState<string | null>(subApplicationId);
  const [tempProcessKey, setTempProcessKey] = useState<string | null>(selectedProcessKey || null);

  // ── Sequential config step tracking ──────────────────────────
  const [selectedProcessId, setSelectedProcessId] = useState<ProcessId | null>(
    (selectedProcessKey as ProcessId) || null
  );
  // Seeded from the stored material: a re-opened (already configured or
  // priced) card used to start with none and show "Complete Configuration".
  const [selectedProcessMaterialId, setSelectedProcessMaterialId] = useState<string | null>(materialId || null);
  const [materialSearchQuery, setMaterialSearchQuery] = useState('');

  // The process definition for the currently selected process
  const activeProcessDef = getProcessDefinition(selectedProcessId);
  const processSteps = getStepsForProcess(selectedProcessId);
  // Real DB-backed materials for this process family — NOT
  // processConfig.ts's hardcoded FDM/SLA/SLS/MJF_MATERIALS catalogs.
  // Those catalogs were a UI-only wishlist (e.g. FDM lists 15 materials
  // like "TPU", "PEEK", "ULTEM 9085") that mostly don't exist as real
  // Material rows — the DB only has 13 FDM materials today, named
  // differently ("TPU 95A"/"TPU 85A", no PEEK/ULTEM at all), and SLA/
  // SLS/MJF have ZERO real materials. Selecting one of the ~10
  // non-matching FDM options (or ANY material under SLA/SLS/MJF) used
  // to silently fall back to `materials[0]?.id` — an arbitrary, often
  // wrong-family material — because the code tried to name-match this
  // hardcoded list against the real admin materials list and had no
  // real error path for "no match." That fallback either mispriced
  // silently (fallback happened to be the same family, no error at
  // all) or 400'd unpredictably (fallback was a different family),
  // depending on unordered query results — the exact "same file,
  // sometimes 200 sometimes 400" pattern found live 2026-08-10 by
  // reproducing the actual customer flow end-to-end with Playwright.
  // Sourcing directly from real materials makes this structurally
  // impossible: materialId IS the real DB id from the moment it's
  // selected, no name-matching or fallback step exists anymore.
  const processMaterials = useMemo(() => materials
    .filter((m) => (m.family ?? 'fdm').toLowerCase() === (selectedProcessId ?? '').toLowerCase())
    .map((m) => ({ id: m.id, name: m.name, density: m.density ?? 1.24, pricePerGram: m.pricePerGram, colors: m.colors })),
    [materials, selectedProcessId]);
  // The chosen material's own colours (set on the Materials page), else the
  // process's standard list (lib/materialColors.ts).
  const processColors = useMemo(() => materialColors(
    processMaterials.find((m) => m.id === selectedProcessMaterialId),
    getColorsForProcess(selectedProcessId),
  ), [processMaterials, selectedProcessMaterialId, selectedProcessId]);
  const isFDM = isFDMProcess(selectedProcessId);

  // Determine which steps are "completed" for sequential reveal
  const isProcessSelected = !!selectedProcessId && (activeProcessDef?.enabled ?? false);
  const isMaterialSelected = isProcessSelected && !!selectedProcessMaterialId;
  const isColorSelected = isMaterialSelected && !!color;
  // Each step needs the previous one, for every process (from #387: with
  // `!isFDM ||` first, non-FDM steps counted as done before a colour was picked).
  const isResolutionSelected = isColorSelected && (!isFDM || !!precisionOptionId);
  const isDensitySelected = isResolutionSelected && (!isFDM || infillPercent > 0);
  const isAllConfigured = isProcessSelected && isMaterialSelected && isColorSelected && isResolutionSelected && isDensitySelected;
  const [customInfillSelected, setCustomInfillSelected] = useState(false);
  const matchedInfillOption =
    !customInfillSelected && !infillOptionId
      ? infillOptions.find((o) => o.percent === infillPercent)
      : undefined;
  const effectiveInfillOptionId = infillOptionId ?? matchedInfillOption?.id ?? null;

  // Sync default precision option from database if it is null.
  // onConfigChange is deliberately NOT a dependency here -- CustomerHomePage.tsx
  // passes it as a fresh inline arrow function on every one of ITS renders
  // (one per item in a .map()), so including it meant this effect re-ran on
  // every unrelated parent render, not just when precisionOptionId/
  // precisionOptions actually changed. If the parent's re-render was itself
  // triggered by a call this effect made, that's an unbounded render loop --
  // confirmed live 2026-09-01 as "Maximum update depth exceeded" (React
  // error #185), crashing inside Radix's FocusScope ref composition on
  // whichever part card had a Dialog mounted at the time. The "latest ref"
  // pattern below calls the CURRENT onConfigChange without making its
  // identity a real trigger for the effect.
  const onConfigChangeRef = useRef(onConfigChange);
  useEffect(() => {
    onConfigChangeRef.current = onConfigChange;
  });
  const hasAutoSelectedPrecisionRef = useRef(false);
  useEffect(() => {
    if (!precisionOptionId && precisionOptions && precisionOptions.length > 0 && !hasAutoSelectedPrecisionRef.current) {
      hasAutoSelectedPrecisionRef.current = true;
      onConfigChangeRef.current({ precisionOptionId: precisionOptions[0].id });
    }
  }, [precisionOptionId, precisionOptions]);

  // Auto-select the cheapest material for the chosen process if none is
  // selected. It used to be the first in the API's (unordered) list, which
  // on production was ULTEM-1010 at Rs 220/g, so a customer clicking
  // through was quoted ULTEM instead of PLA at Rs 8/g (found 2026-10-23).
  const hasAutoSelectedMaterialRef = useRef(false);
  useEffect(() => {
    if (!selectedProcessMaterialId && !materialId && processMaterials.length > 0 && !hasAutoSelectedMaterialRef.current) {
      hasAutoSelectedMaterialRef.current = true;
      const defaultMatId = defaultMaterial(processMaterials).id;
      onConfigChangeRef.current({ materialId: defaultMatId });
      setSelectedProcessMaterialId(defaultMatId);
    }
  }, [selectedProcessMaterialId, processMaterials]);

  // A material that doesn't come in the current colour moves to its first
  // one, so the order never names a colour that material isn't stocked in.
  useEffect(() => {
    if (color && processColors.length > 0 && !processColors.includes(color)) {
      onConfigChangeRef.current({ color: processColors[0] }, { skipRecalc: true });
    }
  }, [color, processColors]);

  // Derived helpers
  const selectedCategory = APPLICATION_CATEGORIES.find((c) => c.id === tempCategoryId) ?? null;
  const selectedSubApp = selectedCategory?.subApplications.find((s) => s.id === tempSubAppId) ?? null;
  const step = localStep;

  // Displayed prices
  const displayUnit = calcResult?.unit_price ?? propUnitPrice ?? 0;
  const displayTotal = calcResult?.total_price ?? propTotalPrice ?? 0;

  const animatedTotal = useAnimatedNumber(displayTotal, { durationMs: 500, decimals: 2 });
  const animatedUnit = useAnimatedNumber(displayUnit, { durationMs: 500, decimals: 2 });

  const isReady = status === 'ready' || status === 'needs_recalculation';
  const [localShow3D, setLocalShow3D] = useState(false);
  const is3DActive = show3D !== undefined ? show3D : localShow3D;
  const setIs3DActive = onShow3DChange !== undefined ? onShow3DChange : setLocalShow3D;
  // A configured part re-opens at Quantity (last step), not back at Process.
  const [activeSection, setActiveSection] = useState<string>(() => (isAllConfigured ? 'quantity' : 'process'));

  const fullWizardSteps = ['process', ...processSteps];
  const activeStepIndex = fullWizardSteps.indexOf(activeSection);

  // The upload-time DFM badge (`localDfm`, above) is computed once, before
  // any material is picked, against generic 45°/2mm thresholds, and never
  // refreshes — so it can go stale the instant the customer chooses a real
  // material. Rather than wait for the optional "Full DFM Report" button,
  // fire the same real, material-aware recheck (dfmCheckerApi's
  // analyzeDfm(), via the existing runFullDfmReport()) automatically the
  // moment the customer steps off the material wizard step — by then
  // `materialId` already reflects their choice (the Material step's
  // onChange calls onConfigChange({ materialId }) before Next is
  // clickable). Its result (dfmV2Report) becomes the new authoritative
  // score/badge via the dfmScore computation above, superseding the stale
  // upload-time one. Reuses runFullDfmReport() rather than a second
  // near-duplicate implementation.
  const prevActiveSectionRef = useRef(activeSection);
  useEffect(() => {
    const prevSection = prevActiveSectionRef.current;
    prevActiveSectionRef.current = activeSection;
    if (prevSection === 'material' && activeSection !== 'material' && rawFile && !dfmV2Loading && materialId !== lastDfmMaterialIdRef.current) {
      runFullDfmReport();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeSection]);

  const handleNextStep = () => {
    if (activeStepIndex >= 0 && activeStepIndex < fullWizardSteps.length - 1) {
      setActiveSection(fullWizardSteps[activeStepIndex + 1]);
    }
  };

  const handlePrevStep = () => {
    if (activeStepIndex > 0) {
      setActiveSection(fullWizardSteps[activeStepIndex - 1]);
    }
  };

  const isStepValid = (stepName: string) => {
    switch (stepName) {
      case 'process': return isProcessSelected;
      case 'dfm': return true;
      case 'material': return isMaterialSelected;
      case 'color': return isColorSelected;
      case 'resolution': return isResolutionSelected;
      case 'density': return isDensitySelected;
      case 'quantity': return true;
      default: return true;
    }
  };

  const renderWizardControls = (stepName: string) => {
    const isLast = fullWizardSteps[fullWizardSteps.length - 1] === stepName;
    const isValid = isStepValid(stepName);

    if (isLast) return null;

    return (
      <div className="flex items-center justify-end mt-4 pt-3 border-t border-border/50">
        <button
          onClick={handleNextStep}
          disabled={!isValid}
          className={cn(
            "px-4 py-1.5 rounded-lg text-xs font-semibold transition-all",
            isValid
              ? "bg-primary text-primary-foreground hover:bg-primary/90 shadow-[0_0_10px_hsl(var(--primary)/0.2)]"
              : "bg-secondary text-muted-foreground opacity-50 cursor-not-allowed"
          )}
        >
          Next
        </button>
      </div>
    );
  };

  // Owns exactly one "fallback" blob URL at a time (created only when no
  // clean/persistent URL is available for `rawFile`, below) and revokes it
  // whenever it's replaced or this component unmounts. Previously this was
  // a useMemo that called URL.createObjectURL() on every recompute
  // (fileUrl/thumbnailUrl/rawFile change) with no matching revoke — each
  // recompute leaked a fresh blob URL for the lifetime of the tab. A
  // useMemo has no cleanup hook, so ownership moved to an effect + state.
  const [fallbackBlobUrl, setFallbackBlobUrl] = useState<string | null>(null);
  useEffect(() => {
    const clean = getCleanModelUrl(fileUrl || thumbnailUrl);
    if (clean || !rawFile) {
      // Nothing owned here — a real URL is available (or there's no raw
      // File to fall back to).
      setFallbackBlobUrl(null);
      return;
    }
    // No persistent/clean URL yet (e.g. the original blob was revoked
    // elsewhere) but we still have the raw File — create a fresh blob URL
    // and revoke it the moment it's superseded or this component unmounts.
    const url = URL.createObjectURL(rawFile);
    setFallbackBlobUrl(url);
    return () => {
      URL.revokeObjectURL(url);
    };
  }, [fileUrl, thumbnailUrl, rawFile]);

  const effectiveModelUrl = useMemo(() => {
    // Try the clean URL first (handles supabase proxy, live blobs, etc.)
    const clean = getCleanModelUrl(fileUrl || thumbnailUrl);
    if (clean) return clean;
    if (fallbackBlobUrl) return fallbackBlobUrl;
    // Last resort: use thumbnailUrl directly (even if stale, ModelViewer will show fallback)
    return thumbnailUrl || null;
  }, [fileUrl, thumbnailUrl, fallbackBlobUrl]);

  // Lock background scroll when 3D modal is open + Escape key to close
  useEffect(() => {
    if (is3DActive) {
      // Lock body scroll
      const prevOverflow = document.body.style.overflow;
      document.body.style.overflow = 'hidden';

      const preventScroll = (e: WheelEvent | TouchEvent) => {
        e.preventDefault();
      };
      const handleEscape = (e: KeyboardEvent) => {
        if (e.key === 'Escape') setIs3DActive(false);
      };
      window.addEventListener('wheel', preventScroll, { passive: false, capture: true });
      window.addEventListener('touchmove', preventScroll, { passive: false, capture: true });
      window.addEventListener('keydown', handleEscape);
      return () => {
        document.body.style.overflow = prevOverflow;
        window.removeEventListener('wheel', preventScroll, { capture: true } as any);
        window.removeEventListener('touchmove', preventScroll, { capture: true } as any);
        window.removeEventListener('keydown', handleEscape);
      };
    }
  }, [is3DActive]);


  const selectedMaterial = materials.find((m) => m.id === materialId);
  const density = selectedMaterial?.density ?? 1.24;
  const volumeCm3 = volumeMm3 ? volumeMm3 / 1000 : 0;
  const mass = slicerResult?.slicer?.filamentGrams ?? slicer?.filamentGrams ?? (volumeCm3 * density);

  // The 3D viewer/thumbnail must show exactly what's actually being
  // priced — never DFM's passive recommendation ahead of it being
  // applied. That split used to exist (a "gatedRotationDeg" that showed
  // the recommended rotation, badged "OPTIMIZED", the instant DFM found
  // one — regardless of whether the customer had applied it, or even
  // whether auto/manual mode was active) and was the actual bug behind
  // "the orientation recommendation doesn't make sense": the model
  // visibly rotated and badged as optimized while the real slice/price
  // still reflected the as-uploaded orientation, until appliedOrientation
  // separately caught up. One truth now — the viewer renders
  // appliedOrientation directly, same value the real slice call uses.
  const viewerRotationDeg = appliedOrientation ?? undefined;

  // ── Calculate handler ─────────────────────────────────────────
  // Real pipeline: fetch/upload the file → real CuraEngine slice at the
  // selected config (material temps/density, layer height, infill) →
  // real /pricing/calculate (DB-configured engine). No client-side math.
  const handleCalculate = async () => { 
    // In-flight dedup — see isCalculatingRef's declaration above. Without
    // this, the orientation apply/revert flow (setAppliedOrientation ->
    // effect -> handleCalculate) plus a fast repeat click could overlap
    // two real /pricing/calculate requests for what the customer sees as
    // one action.
    if (isCalculatingRef.current) return;
    isCalculatingRef.current = true;
    setIsCalculating(true);
    setCalcError(null);

    let fileToAnalyze = rawFile;

    // ── Step 1: Resolve a File object to send to the slicer ───────
    // A large part already in storage isn't downloaded again: the server
    // prices it from its stored copy (or by hand) and needs only its link.
    // Nor is one whose size is unknown with direct uploads on: the server
    // answers from the link alone (a price, or "priced by our team"), so the
    // bytes are never needed here.
    const skipDownload = hasStoredUrl && (tooLargeForEngines || tooLargeForOneRequest || sizeUnknownStored);
    if (!fileToAnalyze && !skipDownload) {
      // No raw file in memory — try to fetch from the stored URL
      const sourceUrl = thumbnailUrl;
      if (!sourceUrl) {
        console.error('Calculate Price failed: No raw file and no source URL.', {
          rawFile,
          thumbnailUrl,
          itemId: id,
          itemName: name,
        });
        setCalcError('Original file not available for analysis. Please re-upload.');
        setIsCalculating(false);
        isCalculatingRef.current = false;
        return;
      }
      try {
        let response;
        let storedFilename = '';
        if (sourceUrl.startsWith('blob:')) {
          response = await fetch(sourceUrl);
        } else {
          // The stored link as-is (full key + signature), on the current backend host.
          storedFilename = sourceUrl.split('?')[0].split('/').pop() || '';
          response = await fetch(getCleanModelUrl(sourceUrl) || sourceUrl);
        }
        if (!response.ok) {
          console.error(`Calculate Price: Fetch failed with status ${response.status}`, response.statusText);
          throw new Error('Failed to download file');
        }

        let finalFilename = name;
        if (storedFilename) {
          const ext = storedFilename.split('.').pop();
          if (ext && !finalFilename.toLowerCase().endsWith(`.${ext}`)) {
            finalFilename = `${name}.${ext}`;
          }
        } else if (!finalFilename.toLowerCase().match(/\.(stl|step|stp|obj|3mf|iges|igs)$/)) {
          finalFilename = `${name}.stl`;
        }

        const blob = await response.blob();
        fileToAnalyze = new File([blob], finalFilename, { type: 'application/octet-stream' });
      } catch (err) {
        console.error('Calculate Price: Failed to fetch original file for analysis:', err, { sourceUrl });
        setCalcError('Failed to fetch original file for analysis.');
        setIsCalculating(false);
        isCalculatingRef.current = false;
        return;
      }
    }

    // ── Step 2: Upload to Supabase if not yet stored ───────────────
    // We do this before slicing so folderPath is always a persistent URL
    // A stored URL may already be on the part's config (an earlier Calculate
    // uploaded it) even while the thumbnail still points at the local blob:
    // reuse it instead of uploading the same file again (#317 -- every
    // recalculation and the project's "Get quote" each wrote a new copy).
    const persistedUrl = storedUrlOf(fileUrl, thumbnailUrl);
    const currentFileUrl = persistedUrl || thumbnailUrl || '';
    const alreadyUploaded = Boolean(persistedUrl);
    let finalFileUrl = currentFileUrl;
    let localUploadError = '';
    if (!alreadyUploaded && fileToAnalyze) {
      try {
        const controller = new AbortController();
        uploadAbortRef.current = controller;
        const uploadRes = await uploadFiles([fileToAnalyze], undefined, {
          signal: controller.signal,
          onProgress: (p) => setUploadProgress(p),
        });
        const persistentUrl = uploadRes.files?.[0]?.url;
        const bbox = uploadRes.files?.[0]?.boundingBoxMm;
        if (bbox) setServerBoundingBox(bbox);
        if (persistentUrl) {
          finalFileUrl = persistentUrl;
          // Persist to config.fileUrl and file.url in the store
          onConfigChange({ fileUrl: persistentUrl } as any);
          onFileUploaded?.(persistentUrl);
        } else {
          localUploadError = "Upload successful but no URL returned by backend.";
        }
      } catch (uploadErr: any) {
        if (isUploadCancelled(uploadErr)) {
          setCalcError('Upload cancelled.');
          setIsCalculating(false);
          isCalculatingRef.current = false;
          return;
        }
        console.warn('Upload before calculate failed — proceeding without stored URL:', uploadErr);
        localUploadError = extractErrorMessage(uploadErr, String(uploadErr));
      } finally {
        uploadAbortRef.current = null;
        setUploadProgress(null);
      }
    }

    if (finalFileUrl.startsWith('blob:')) {
      const errMsg = localUploadError
        ? `Upload failed: ${localUploadError}`
        : 'File upload is still in progress. Please wait a few seconds and try again.';
      setCalcError(errMsg);
      setIsCalculating(false);
      isCalculatingRef.current = false;
      return;
    }

    setIsCalculating(true);
    setCalcError(null);
    setCalcResult(null);
    setSlicerResult(null);

    try {
      if (!fileToAnalyze && !skipDownload) {
        throw new Error('No file available to slice.');
      }

      // Single-slice architecture (2026-08-08): the backend's /calculate
      // does the ONE real slice for this quote itself (material temps/
      // density via materialKey, layer height, infill, support, and DFM
      // auto-orient rotation angles) and returns its own geometry/slicer
      // stats alongside the price. Previously this called slicerAnalyze()
      // here for a preview AND calculatePrice() separately (which does its
      // own server-side slice) — two slices, two chances to diverge, and
      // the customer-visible preview didn't actually determine the price.
      // Also, that separate preview call was the only one sending rotation
      // — calculatePrice()'s config never carried rotationXDeg/YDeg/ZDeg,
      // so an applied DFM auto-orient silently never reached the priced
      // slice. Threading appliedOrientation into this one remaining call
      // fixes both.
      const uploadedFileId = finalFileUrl || name;
      const pricing = await calculatePrice({
        uploadedFileId,
        config: {
          // The customer's real file name, so quotes and orders never fall
          // back to the storage hash (uploadedFileId here is a shared URL).
          fileName: rawFile?.name || (/\.[a-z0-9]{2,4}$/i.test(name) ? name : `${name}.stl`),
          materialId,
          infillPercent,
          // The resolution the customer picked (a PrecisionOption id). The
          // legacy precisionId is a stale '2' code that matched no option, so
          // every quote was priced at the default 0.2 mm whatever they chose.
          precisionId: precisionOptionId || precisionId,
          quantity,
          processId: selectedProcessKey ?? undefined,
          rotationXDeg: appliedOrientation ? appliedOrientation[0] : undefined,
          rotationYDeg: appliedOrientation ? appliedOrientation[1] : undefined,
          rotationZDeg: appliedOrientation ? appliedOrientation[2] : undefined,
          // Supports are automatic, as in Fracktory with Generate Support on:
          // the slice adds them only where an overhang needs them, so a part
          // without overhangs prices exactly as before. Not a customer choice.
          supportMode: 'auto',
          // Was missing from this call entirely — the customer's selected
          // color never reached the QuoteLineItem/OrderItem the internal
          // order view reads, so it always showed up as unset there
          // regardless of what was actually picked (issue #132).
          color,
        },
        dfmMeasurements: dfmV2Report ? {
          overhang: dfmV2Report.overhang?.overhang_percentage ?? 0,
          thin_wall: dfmV2Report.wall_thickness?.thin_wall_percentage ?? 0,
          manifold: dfmV2Report.mesh_integrity?.is_manifold ?? true,
          support_burn: 0,
          oversize: dfmV2Report.build_volume ? !dfmV2Report.build_volume.fits : false,
          trapped_volume: dfmV2Report.cavity?.total_trapped_volume_mm3 ?? 0,
          score: dfmV2Report.score,
        } : (localDfm ? {
          overhang: localDfm.overhang?.overhang_percentage ?? 0,
          thin_wall: localDfm.thin_wall?.thin_wall_percentage ?? 0,
          manifold: localDfm.manifold?.is_manifold ?? true,
          support_burn: 0,
          oversize: false,
        } : undefined),
      });

      // pricing.slicer/.geometry are honestly typed as untyped dicts (the
      // backend's PriceResponse model declares them as bare `Optional[dict]`
      // — see api.ts's calculatePrice) — this cast asserts the same shape
      // this code already implicitly assumed before that typing existed,
      // now explicit instead of hidden behind an `any`. Not newly verified
      // here; narrowing the backend model itself is the real fix, tracked
      // as a follow-up alongside charges/fitReport/resolvedMachine.
      const slicerStats = (pricing.slicer ?? {}) as SlicerAnalysisResult['slicer'];
      const geometryStats = (pricing.geometry ?? {}) as SlicerAnalysisResult['geometry'];
      setSlicerResult({ slicer: slicerStats, geometry: geometryStats });
      // Persist to the store so config changes elsewhere can reflect the
      // real slice that actually produced this price.
      onSlicerAnalyzed?.(slicerStats);

      setCalcResult(pricing);
      hasCalculatedOnceRef.current = true;
      // The server's reasons for consult/block, shown on the part line (#343).
      const dfmReasons = ((pricing.fitReport ?? []) as Array<{ action?: string; check?: string; message?: string }>)
        .filter((v) => v.action === 'consult' || v.action === 'block')
        .map((v) => v.message || DFM_CHECK_REASONS[v.check ?? ''] || 'Flagged by a manufacturing check');
      onPriceCalculated?.(pricing.unit_price, pricing.total_price, slicerStats, localDfm, geometryStats, pricing.quoteLineId, pricing.dfmVerdict, pricing.dfmScore, dfmReasons);
    } catch (err: unknown) {
      const isTimeout =
        (err as any)?.code === 'ECONNABORTED' ||
        (err as any)?.code === 'ETIMEDOUT' ||
        (err as any)?.name === 'TimeoutError' ||
        axios.isCancel(err) ||
        (typeof (err as any)?.message === 'string' &&
          ((err as any).message.toLowerCase().includes('timeout') ||
           (err as any).message.toLowerCase().includes('timed out')));

      const msg = isTimeout
        ? 'Request timed out, please retry'
        : extractErrorMessage(err, "We couldn't price this part. Try again, or ask an engineer to price it.");
      setCalcError(msg);
      onPriceFailed?.(msg, !isTimeout && (err as any)?.response?.status === 422);
    } finally {
      setIsCalculating(false);
      isCalculatingRef.current = false;
    }
  };





  // ── Main render ─────────────────────────────────────────────────
  return (
    <div
      ref={cardRef}
      className={cn(
        'group relative [perspective:1500px]',
        step !== 'done' && 'md:col-span-1',
      )}
    >
      <div
        className={cn(
          "w-full h-full relative transition-all duration-700",
          "hover:-translate-y-1 hover:scale-[1.003]"
        )}
      >
        {/* FRONT FACE */}
        <div
          className={cn(
            'w-full h-full rounded-xl border border-border bg-card flex flex-col shadow-card overflow-hidden transition-shadow duration-500',
            'hover:border-primary/50 hover:shadow-elevated dark:hover:shadow-[0_0_30px_hsl(var(--primary)/0.15)]'
          )}
        >
          {/* Header with thumbnail */}
          <div className="relative bg-secondary/10 flex flex-col items-center border-b border-border/50">
            {/* Top-left controls: Bulk Select & DFM Badge */}
            <div className="absolute top-3 left-3 z-10 flex flex-col gap-2 items-start">
              {onSelectForBulk && (
                <input
                  type="checkbox"
                  checked={isSelectedForBulk}
                  onChange={(e) => onSelectForBulk(e.target.checked)}
                  className="w-5 h-5 rounded border-gray-400 bg-black/20 text-primary focus:ring-primary cursor-pointer hover:ring-2 hover:ring-primary/50"
                />
              )}
              
              {/* DFM Status Badge */}
              {localDfm && (
                <div
                  className={cn(
                    'px-2 py-1 rounded text-[10px] font-bold tracking-wider shadow-sm flex items-center gap-1.5 cursor-pointer backdrop-blur-sm transition-colors border',
                    (dfmScore ?? 0) >= 80
                      ? 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/20 hover:bg-emerald-500/20'
                      : (dfmScore ?? 0) >= 30
                      ? 'bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/20 hover:bg-amber-500/20'
                      : 'bg-red-500/10 text-red-600 dark:text-red-400 border-red-500/20 hover:bg-red-500/20'
                  )}
                  onClick={() => setActiveSection(activeSection === 'dfm' ? 'process' : 'dfm')}
                >
                  <Activity className="h-3 w-3" />
                  {dfmScore ?? 0}/100
                </div>
              )}
            </div>

            {/* Remove button (absolute top-right) */}
            <div className="absolute top-3 right-3 z-10">
              <AlertDialog>
                <AlertDialogTrigger asChild>
                  <button
                    className="p-1.5 rounded-lg bg-black/20 hover:bg-black/40 text-white/70 hover:text-red-400 backdrop-blur-sm transition-colors shrink-0"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </AlertDialogTrigger>
                <AlertDialogContent className="bg-card border-border text-foreground shadow-elevated rounded-2xl" onClick={(e) => e.stopPropagation()}>
                  <AlertDialogHeader>
                    <AlertDialogTitle className="text-foreground">Remove part?</AlertDialogTitle>
                    <AlertDialogDescription className="text-muted-foreground">
                      Are you sure you want to remove <strong className="text-foreground">"{name}"</strong>? This will permanently delete the part and all configured settings.
                    </AlertDialogDescription>
                  </AlertDialogHeader>
                  <AlertDialogFooter>
                    <AlertDialogCancel className="border-border hover:bg-secondary text-foreground bg-transparent rounded-xl">
                      Cancel
                    </AlertDialogCancel>
                    <AlertDialogAction
                      onClick={onRemove}
                      className="bg-destructive hover:bg-destructive/90 text-destructive-foreground rounded-xl shadow-sm"
                    >
                      Remove
                    </AlertDialogAction>
                  </AlertDialogFooter>
                </AlertDialogContent>
              </AlertDialog>
            </div>

            {/* Full width Thumbnail */}
            <div className="w-full h-44 bg-secondary/10 relative">
              {status === 'analyzing' ? (
                <div className="w-full h-full flex items-center justify-center"><Loader2 className="h-8 w-8 text-primary animate-spin" /></div>
              ) : status === 'error' ? (
                <div className="w-full h-full flex flex-col gap-2 items-center justify-center">
                  <AlertCircle className="h-8 w-8 text-red-400" />
                  {onRetry && (
                    <button
                      onClick={onRetry}
                      className="text-xs bg-red-500/20 text-red-400 px-3 py-1.5 rounded-md hover:bg-red-500/30 transition-colors flex items-center gap-1"
                    >
                      <RefreshCw className="h-3 w-3" /> Retry
                    </button>
                  )}
                </div>
              ) : tooLargeForPreview ? (
                <LargeFilePreview
                  fileName={rawFile?.name || name}
                  sizeBytes={partSizeBytes}
                  boundingBox={serverBoundingBox ?? (boundingBox && boundingBox.some((v) => v > 0) ? boundingBox : null)}
                  note={partSizeBytes > 0 ? undefined : (uploadConfigLoaded ? 'Preview not shown: file size unknown' : 'Loading preview…')}
                />
              ) : (
                <Dialog open={is3DActive} onOpenChange={setIs3DActive}>
                  <DialogTrigger asChild>
                    <div 
                      className="w-full h-full cursor-pointer group/thumb relative"
                      onMouseEnter={preloadModelViewer}
                      onFocus={preloadModelViewer}
                    >
                      <ModelThumbnail
                        modelUrl={thumbnailUrl}
                        className="w-full h-full rounded-none border-0 shadow-none hover:shadow-none hover:-translate-y-0 bg-transparent hover:border-transparent [&_.hud-corner]:hidden pointer-events-none"
                        rotationDeg={viewerRotationDeg}
                      />
                      {appliedOrientation && (
                        <div className="absolute top-3 left-1/2 -translate-x-1/2 px-2.5 py-0.5 rounded-full text-[9px] font-bold tracking-widest bg-emerald-500/10 text-emerald-400 border border-emerald-500/30 backdrop-blur-md shadow-sm pointer-events-none flex items-center gap-1 z-20">
                          <span className="w-1.5 h-1.5 rounded-full bg-emerald-400/80 animate-pulse"></span>
                          OPTIMIZED
                        </div>
                      )}
                    </div>
                  </DialogTrigger>
                  <DialogContent
                    hideCloseButton
                    onPointerDownOutside={(e) => {
                      if (isInteractingViewerRef.current) {
                        e.preventDefault();
                      }
                    }}
                    onInteractOutside={(e) => {
                      if (isInteractingViewerRef.current) {
                        e.preventDefault();
                      }
                    }}
                    className="max-w-4xl w-[90vw] h-[80vh] p-0 overflow-hidden bg-black/90 border-primary/20 animate-modal-flip"
                  >
                    <div
                      className="w-full h-full"
                      onPointerDown={() => { isInteractingViewerRef.current = true; }}
                      onPointerUp={() => { setTimeout(() => { isInteractingViewerRef.current = false; }, 150); }}
                    >
                      <Suspense
                        fallback={
                          <div className="flex h-full w-full items-center justify-center">
                            <Loader2 className="h-6 w-6 animate-spin text-white/60" />
                          </div>
                        }
                      >
                        <ModelViewer
                          className="w-full h-full"
                          fileUrl={effectiveModelUrl || thumbnailUrl}
                          fileName={name}
                          materialDensity={density}
                          rotationDeg={viewerRotationDeg}
                          onClose={() => setIs3DActive(false)}
                        />
                      </Suspense>
                    </div>
                  </DialogContent>
                </Dialog>
              )}
            </div>

            {uploadProgress && (
              <div className="px-4 pt-3">
                <UploadProgressBar
                  percent={uploadProgress.percent}
                  loaded={uploadProgress.loaded}
                  total={uploadProgress.total}
                  onCancel={() => uploadAbortRef.current?.abort()}
                />
              </div>
            )}

            {/* Info below thumbnail: Filename, Dimensions and Volume combined */}
            <div className="w-full px-4 py-3 bg-card/60 backdrop-blur-md relative overflow-hidden border-t border-border/40">
              {/* Subtle top glow */}
              <div className="absolute top-0 inset-x-0 h-[1px] bg-gradient-to-r from-transparent via-primary/30 to-transparent"></div>
              {/* The large-file placeholder above already names the file. */}
              {!(tooLargeForPreview && status !== 'analyzing' && status !== 'error') && (
                <p className="truncate font-mono text-xs font-medium text-foreground mb-1" title={name}>
                  {name}
                </p>
              )}
              <div className="flex items-center justify-between">
                {boundingBox && (
                  <div className="text-[10px] sm:text-[11px] text-muted-foreground font-mono tracking-wider flex-1">
                    {boundingBox[0].toFixed(1)} <span className="text-muted-foreground/50 mx-0.5">×</span> {boundingBox[1].toFixed(1)} <span className="text-muted-foreground/50 mx-0.5">×</span> {boundingBox[2].toFixed(1)} mm
                  </div>
                )}

                {status === 'ready' && (
                  <div className="flex items-center gap-1.5 pl-2 border-l border-border/50">
                    <span className="text-[8px] uppercase tracking-[0.1em] text-muted-foreground">Vol:</span>
                    <span className="font-mono text-foreground font-bold text-[11px] tracking-tight">
                      {volumeCm3 > 0 ? volumeCm3.toFixed(2) : '0.00'} <span className="text-[9px] text-muted-foreground font-normal">cm³</span>
                    </span>
                  </div>
                )}
              </div>
            </div>
            <div className="px-4 pb-3">
                {/* ── DFM Analysis ── */}
                <div className="space-y-2">
                  {/* DFM Orientation Recommendation Card (C1) */}
                  {recommendedOrientation && (
                  <div className="rounded-lg bg-primary/5 border border-primary/20 p-3 text-xs space-y-2">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2 text-primary font-medium">
                        <RotateCw className="h-4 w-4" />
                        <span>Recommended print orientation</span>
                      </div>
                      <div className="flex items-center gap-1 bg-background/50 rounded p-0.5 border border-border/50 text-[10px]">
                        <button
                          type="button"
                          onClick={() => setOrientationMode('auto')}
                          className={cn(
                            "px-2 py-0.5 rounded font-medium transition-colors",
                            orientationMode === 'auto' ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"
                          )}
                        >
                          Auto
                        </button>
                        <button
                          type="button"
                          onClick={() => setOrientationMode('manual')}
                          className={cn(
                            "px-2 py-0.5 rounded font-medium transition-colors",
                            orientationMode === 'manual' ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"
                          )}
                        >
                          Manual
                        </button>
                      </div>
                    </div>

                    <p className="text-muted-foreground text-[11px]">
                      Recommended orientation: <code className="bg-background px-1 py-0.5 rounded text-foreground font-mono text-[10px]" data-testid="dfm-recommended-orientation-coords">[{recommendedOrientation.join('°, ')}°]</code>
                    </p>

                    <div className="flex items-center gap-2 pt-1">
                      {appliedOrientation ? (
                        <>
                          <span className="text-emerald-400 font-medium text-[11px] flex items-center gap-1">
                            <Check className="h-3 w-3" /> Applied [{appliedOrientation.join('°, ')}°]
                          </span>
                          <button
                            type="button"
                            onClick={handleRevertOrientation}
                            disabled={isCalculating}
                            className="ml-auto px-2 py-1 bg-secondary text-secondary-foreground hover:bg-secondary/80 disabled:opacity-40 disabled:cursor-not-allowed rounded text-[11px] font-medium transition-colors"
                          >
                            Reset
                          </button>
                        </>
                      ) : (
                        <button
                          type="button"
                          onClick={() => handleApplyOrientation()}
                          disabled={isCalculating}
                          className="px-2.5 py-1 bg-primary text-primary-foreground hover:bg-primary/90 disabled:opacity-40 disabled:cursor-not-allowed rounded text-[11px] font-medium transition-colors ml-auto flex items-center gap-1"
                        >
                          <RotateCw className="h-3 w-3" /> Apply Recommendation
                        </button>
                      )}
                    </div>
                  </div>
                )}



                
              </div>
            </div>
                {/* Recommendations & Disclaimer */}
                {(localDfm?.recommendations?.length > 0 || localDfm?.fdm_approximation_note) && (
                  <div className="w-full bg-secondary/50 border-t border-border/40 px-4 py-3 text-xs">
                    <div className="flex items-center gap-2 text-foreground font-semibold mb-2">
                      <Sparkles className="h-4 w-4 text-emerald-400" />
                      <span>Recommendations</span>
                    </div>
                    <div className="pt-2 border-t border-white/5">
                      {localDfm?.recommendations?.length > 0 && (
                        <ul className="space-y-1.5">
                          {localDfm.recommendations.map((rec, i) => (
                            <li key={i} className="text-muted-foreground">{rec}</li>
                          ))}
                        </ul>
                      )}
                      {localDfm?.fdm_approximation_note && (
                        <div className="mt-3 p-2 rounded-md bg-primary/10 text-primary border border-primary/20 font-medium">
                          {localDfm.fdm_approximation_note}
                        </div>
                      )}
                    </div>
                  </div>
                )}
                {/* Full DFM Report (apps/dfm's raw report) */}
                {rawFile && (
                  <div className="w-full bg-secondary/50 border-t border-border/40 px-4 py-3 text-xs">
                    {dfmV2Loading ? (
                      <div className="flex items-center justify-center gap-2 text-muted-foreground py-1">
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        Running the printability check…
                      </div>
                    ) : dfmV2Error ? (
                      <p className="text-red-400">{dfmV2Error}</p>
                    ) : dfmV2Report ? (
                      <div className="space-y-2">
                        <div
                          className="flex items-center justify-between cursor-pointer p-2 -mx-2 rounded-md hover:bg-muted/50 dark:hover:bg-white/5 transition-colors select-none"
                          onClick={() => setIsDfmReportExpanded(!isDfmReportExpanded)}
                        >
                          <div className="flex items-center gap-2">
                            <span className={cn(
                              "font-semibold uppercase tracking-wider text-[11px]",
                              dfmV2Report.checks.filter(c => c.verdict !== 'pass').length > 2 ? "text-red-600 dark:text-red-400" : dfmV2Report.checks.some(c => c.verdict !== 'pass') ? "text-amber-700 dark:text-amber-400" : "text-emerald-700 dark:text-emerald-400"
                            )}>
                              Printability check

                            </span>
                            {dfmV2Report.checks.some(c => c.verdict !== 'pass') ? (
                              <AlertCircle className={cn("h-4 w-4 animate-blink-fast", dfmV2Report.checks.filter(c => c.verdict !== 'pass').length > 2 ? "text-red-600 dark:text-red-400" : "text-amber-700 dark:text-amber-400")} />
                            ) : (
                              <Check className="h-4 w-4 text-emerald-700 dark:text-emerald-400 animate-blink-fast" />
                            )}
                          </div>
                          <div className="flex items-center gap-2">
                            <span className={cn(
                              'font-mono font-bold text-xs mr-1',
                              dfmV2Report.score >= 80 ? 'text-emerald-700 dark:text-emerald-400' : dfmV2Report.score >= 30 ? 'text-amber-700 dark:text-amber-400' : 'text-red-600 dark:text-red-400',
                            )}>
                              {dfmV2Report.score}/100
                            </span>
                            <ChevronDown className={cn("h-4 w-4 text-muted-foreground transition-transform", isDfmReportExpanded ? "rotate-180" : "")} />
                          </div>
                        </div>
                        {isDfmReportExpanded && (
                          <div className="space-y-1 border-t border-border/40 dark:border-white/5 pt-2">
                            {dfmV2Report.checks.map((c) => {
                              const isExpanded = c.verdict !== 'pass' && !collapsedChecks[c.name];
                              return (
                                <div key={c.name} className="flex flex-col text-muted-foreground">
                                  <div
                                    className={cn(
                                      "flex items-center justify-between",
                                      c.verdict !== 'pass' && "cursor-pointer hover:bg-muted/50 dark:hover:bg-white/5 p-1 -mx-1 rounded transition-colors"
                                    )}
                                    onClick={() => {
                                      if (c.verdict !== 'pass') {
                                        setCollapsedChecks(prev => ({ ...prev, [c.name]: !collapsedChecks[c.name] }));
                                      }
                                    }}
                                  >
                                    <span className="flex items-center gap-1.5">
                                      {c.name}
                                      {c.verdict !== 'pass' && (
                                        <ChevronDown
                                          className={cn(
                                            "h-3 w-3 transition-transform duration-200",
                                            isExpanded ? "rotate-180" : ""
                                          )}
                                        />
                                      )}
                                    </span>
                                    <span className={cn(
                                      c.verdict === 'pass' ? 'text-emerald-700 dark:text-emerald-400' : c.verdict === 'warn' ? 'text-amber-700 dark:text-amber-400' : 'text-red-600 dark:text-red-400',
                                    )}>
                                      {c.verdict === 'pass' ? '✓' : c.verdict === 'warn' ? '⚠' : '✗'}
                                    </span>
                                  </div>
                                  {isExpanded && (
                                    <div className={cn(
                                      "text-[10px] mt-1 p-2 rounded border whitespace-pre-wrap leading-relaxed animate-in fade-in slide-in-from-top-1",
                                      c.verdict === 'warn' ? "bg-amber-500/10 text-amber-900 dark:text-amber-300/90 border-amber-500/30 dark:border-amber-500/20" : "bg-red-500/10 text-red-900 dark:text-red-300/90 border-red-500/30 dark:border-red-500/20"
                                    )}>
                                      {c.detail}
                                      {c.name === 'Auto Orientation' && dfmV2Report.auto_orient && dfmV2Report.auto_orient.improvement_percent > 0 && thumbnailUrl && (
                                        <div className="mt-2 grid grid-cols-2 gap-2">
                                          <div className="flex flex-col gap-1 items-center">
                                            <span className="text-[8px] uppercase tracking-wider text-muted-foreground/80">Original</span>
                                            <div className="w-full aspect-square rounded overflow-hidden bg-black/20 relative">
                                              <ModelThumbnail
                                                modelUrl={thumbnailUrl}
                                                className="w-full h-full rounded-none border-0 shadow-none hover:shadow-none hover:-translate-y-0 bg-transparent hover:border-transparent [&_.hud-corner]:hidden cursor-default pointer-events-none"
                                              />
                                            </div>
                                          </div>
                                          <div className="flex flex-col gap-1 items-center">
                                            <span className="text-[8px] uppercase tracking-wider text-emerald-400/80">Optimized</span>
                                            <div className="w-full aspect-square rounded overflow-hidden bg-black/20 relative border border-emerald-500/20">
                                              <ModelThumbnail
                                                modelUrl={thumbnailUrl}
                                                className="w-full h-full rounded-none border-0 shadow-none hover:shadow-none hover:-translate-y-0 bg-transparent hover:border-transparent [&_.hud-corner]:hidden cursor-default pointer-events-none"
                                                rotationDeg={[
                                                  dfmV2Report.auto_orient.best_orientation.rotation_x_deg,
                                                  dfmV2Report.auto_orient.best_orientation.rotation_y_deg,
                                                  dfmV2Report.auto_orient.best_orientation.rotation_z_deg
                                                ]}
                                              />
                                            </div>
                                          </div>
                                        </div>
                                      )}
                                    </div>
                                  )}
                                    {/* ── Optimise Model button ── */}
                                    {c.name === 'Auto Orientation' && dfmV2Report.auto_orient &&
                                      dfmV2Report.auto_orient.improvement_percent > 0 &&
                                      recommendedOrientation && (
                                        <div className="mt-3">
                                          {bakeError && (
                                            <p className="text-[10px] text-red-400 mb-1.5">{bakeError}</p>
                                          )}
                                          <button
                                            id={`optimise-model-${id}`}
                                            onClick={handleOptimiseModel}
                                            disabled={isBakingRotation}
                                            className="w-full flex items-center justify-center gap-1.5 px-3 py-1.5 text-[11px] font-semibold rounded-md bg-emerald-500/15 text-emerald-400 border border-emerald-500/30 hover:bg-emerald-500/25 hover:border-emerald-500/50 transition-all duration-150 disabled:opacity-50 disabled:cursor-not-allowed"
                                          >
                                            {isBakingRotation ? (
                                              <>
                                                <Loader2 className="h-3 w-3 animate-spin" />
                                                Applying orientation…
                                              </>
                                            ) : (
                                              <>
                                                <Sparkles className="h-3 w-3" />
                                                Optimize model
                                              </>
                                            )}
                                          </button>
                                        </div>
                                      )}
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    ) : null}
                  </div>
                )}
            {/* End of Header */}
          </div>

          {/* Body */}
          <div className="flex flex-col flex-1 min-h-0 overflow-hidden">


            {/* Configuration Panel (shown when step === 'done') */}
            {step === 'done' && isReady && (
              <div className="p-3 space-y-2">

                {/* ═══ Wizard Stepper ═══ */}
                <div className="flex items-center gap-1.5 mb-4 overflow-x-auto pb-1 text-[10px] uppercase font-bold text-muted-foreground/50 no-scrollbar w-full">
                  {fullWizardSteps.map((stepName, i) => {
                    const isPast = activeStepIndex > i;
                    const isActive = activeSection === stepName;
                    const isClickable = isPast || (i > 0 && isStepValid(fullWizardSteps[i - 1]));
                    return (
                      <div key={stepName} className="flex items-center gap-1.5 whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => isClickable && setActiveSection(stepName)}
                          className={cn(
                            "transition-colors duration-200 outline-none",
                            isActive ? "text-primary border-b border-primary pb-0.5" :
                            isPast ? "text-foreground hover:text-primary cursor-pointer" : "cursor-not-allowed"
                          )}
                        >
                          {stepName === 'dfm' ? 'DFM ANALYSIS' : stepName.toUpperCase()}
                        </button>
                        {i < fullWizardSteps.length - 1 && <ChevronRight className="h-3 w-3 mx-0.5 opacity-30" />}
                      </div>
                    );
                  })}
                </div>

                {/* ═══ Sequential Configuration Steps ═══ */}
                <div className="relative">

                  {/* ── Step 1: Process ── */}
                  <div className={cn('rounded-lg border p-2.5 transition-all duration-300', activeSection === 'process' ? 'border-primary/50 bg-primary/[0.03] shadow-[0_0_12px_hsl(var(--primary)/0.08)]' : 'border-border/70 bg-card/60', activeSection !== 'process' && "hidden")}>
                    <div
                      className="flex items-center justify-between cursor-pointer hover:opacity-80 select-none"
                      onClick={() => setActiveSection(activeSection === 'process' ? '' : 'process')}
                    >
                      <label className="text-xs font-bold text-foreground uppercase tracking-wider cursor-pointer">Process</label>
                      <div className="flex items-center gap-1.5">
                        {/* Badge only when collapsed: the open section already shows it (#387). */}
                        {activeSection !== 'process' && isProcessSelected && (
                          <span className="text-xs font-semibold text-primary">{activeProcessDef?.label}</span>
                        )}
                        <ChevronDown className={cn("h-3.5 w-3.5 text-muted-foreground transition-transform duration-200", activeSection === 'process' && "rotate-180 text-primary")} />
                      </div>
                    </div>
                    {activeSection === 'process' && (
                      <>
                        <div className="grid grid-cols-5 gap-1.5 mt-2.5 animate-in fade-in slide-in-from-top-2 duration-300">
                          {PROCESS_DEFINITIONS.map((proc) => {
                            const isClickable = proc.enabled;

                            return (
                              <button
                                key={proc.id}
                                disabled={!isClickable}
                                onClick={() => {
                                  if (!isClickable) return;
                                  setSelectedProcessId(proc.id);
                                  // Real DB material for this process's family, not
                                  // processConfig.ts's hardcoded catalog — see the
                                  // processMaterials derivation above for why. A
                                  // process with zero real materials (SLA/SLS/MJF
                                  // today) correctly gets no default rather than an
                                  // arbitrary fdm material silently substituted in.
                                  const realDefaultMat = materials.find(
                                    (m) => (m.family ?? 'fdm').toLowerCase() === proc.id.toLowerCase()
                                  );
                                  setSelectedProcessMaterialId(realDefaultMat?.id ?? null);
                                  if (realDefaultMat) {
                                    onConfigChange({
                                      selectedProcessKey: proc.id,
                                      materialId: realDefaultMat.id,
                                      color: proc.colors[0] || 'White',
                                    });
                                  } else {
                                    onConfigChange({
                                      selectedProcessKey: proc.id,
                                      color: proc.colors[0] || 'White',
                                    });
                                  }
                                  setMaterialSearchQuery('');
                                  setCalcResult(null);
                                }}
                                className={cn(
                                  'relative px-1 py-2 rounded-lg text-[11px] font-semibold transition-all duration-200 text-center',
                                  !proc.enabled
                                    ? 'opacity-40 cursor-not-allowed bg-secondary/50 text-muted-foreground border border-border/50'
                                    : selectedProcessId === proc.id
                                      ? 'bg-primary text-primary-foreground shadow-[0_0_10px_hsl(var(--primary)/0.3)] border border-primary'
                                      : 'bg-secondary/80 text-foreground border border-border hover:border-primary/50 hover:bg-secondary'
                                )}
                              >
                                <div className="flex flex-col items-center justify-center gap-0.5">
                                  <span>{proc.label}</span>
                                  {!proc.enabled && (
                                    <span className="text-[7px] px-1.5 py-[1px] rounded-full border border-primary/30 bg-primary/10 text-primary uppercase tracking-widest animate-pulse">
                                      Soon
                                    </span>
                                  )}
                                </div>
                              </button>
                            )
                          })}
                        </div>
                        {renderWizardControls('process')}
                      </>
                    )}
                  </div>




                  {/* ── Step 3: Material ── */}
                  {isProcessSelected && processSteps.includes('material') && (
                    <div className={cn('step-reveal rounded-lg border p-2.5 transition-all duration-300', activeSection === 'material' ? 'border-primary/50 bg-primary/[0.03]' : 'border-border/70 bg-card/60', activeSection !== 'material' && "hidden")}>
                      <div
                        className="flex items-center justify-between cursor-pointer hover:opacity-80 select-none"
                        onClick={() => setActiveSection(activeSection === 'material' ? '' : 'material')}
                      >
                        <label className="text-xs font-bold text-foreground uppercase tracking-wider cursor-pointer">Material</label>
                        <div className="flex items-center gap-1.5">
                          {isMaterialSelected && (
                            <span className="text-xs font-semibold text-primary">
                              {processMaterials.find(m => m.id === selectedProcessMaterialId)?.name}
                            </span>
                          )}
                          <ChevronDown className={cn("h-3.5 w-3.5 text-muted-foreground transition-transform duration-200", activeSection === 'material' && "rotate-180 text-primary")} />
                        </div>
                      </div>
                      {activeSection === 'material' && (
                        <div className="mt-2.5 animate-in fade-in slide-in-from-top-2 duration-300">
                          {processMaterials.length === 0 && (
                            <p className="text-[11px] text-muted-foreground mb-2">
                              No materials are configured for {activeProcessDef?.label} yet — please pick a different process or check back soon.
                            </p>
                          )}
                          <select
                            disabled={processMaterials.length === 0}
                            value={selectedProcessMaterialId || ''}
                            onChange={(e) => {
                              // val IS the real DB material id now — processMaterials
                              // is derived straight from `materials` (see above), so
                              // there's no separate hardcoded-id-to-real-id lookup or
                              // fallback needed anymore.
                              const val = e.target.value;
                              if (val) {
                                setSelectedProcessMaterialId(val);
                                onConfigChange({ materialId: val });
                                setCalcResult(null);
                              }
                            }}
                            className="w-full bg-secondary/80 border border-border rounded text-[11px] p-2 text-foreground focus:ring-1 focus:ring-primary focus:border-primary outline-none"
                          >
                            <option value="" disabled>Select a material...</option>
                            {processMaterials.map((mat) => (
                              <option key={mat.id} value={mat.id}>
                                {mat.name}
                              </option>
                            ))}
                          </select>
                          {renderWizardControls('material')}
                        </div>
                      )}
                    </div>
                  )}

                  {/* ── Step 4: Color ── */}
                  {isMaterialSelected && processSteps.includes('color') && (
                    <div className={cn('step-reveal rounded-lg border p-2.5 transition-all duration-300', activeSection === 'color' ? 'border-primary/50 bg-primary/[0.03]' : 'border-border/70 bg-card/60', activeSection !== 'color' && "hidden")}>
                      <div
                        className="flex items-center justify-between cursor-pointer hover:opacity-80 select-none"
                        onClick={() => setActiveSection(activeSection === 'color' ? '' : 'color')}
                      >
                        <label className="text-xs font-bold text-foreground uppercase tracking-wider cursor-pointer">Color</label>
                        <div className="flex items-center gap-1.5">
                          {isColorSelected && (
                            <span className="text-xs font-semibold text-primary">{color}</span>
                          )}
                          <ChevronDown className={cn("h-3.5 w-3.5 text-muted-foreground transition-transform duration-200", activeSection === 'color' && "rotate-180 text-primary")} />
                        </div>
                      </div>
                      {activeSection === 'color' && (
                        <>
                          <div className="mt-2.5 flex flex-wrap gap-2 animate-in fade-in slide-in-from-top-2 duration-300">
                            {processColors.map((c) => {
                              // A colour name the browser can't draw (e.g. "Natural")
                              // shows as a labelled chip instead of an empty circle.
                              const swatch = c.toLowerCase() !== 'clear' && typeof CSS !== 'undefined' && CSS.supports?.('color', c);
                              return (
                                <button
                                  key={c}
                                  onClick={() => {
                                    onConfigChange({ color: c }, { skipRecalc: true });
                                    setCalcResult(null);
                                  }}
                                  className={cn(
                                    'transition-all shadow-sm border',
                                    swatch ? 'w-6 h-6 rounded-full' : 'h-6 px-2 rounded-full text-[11px] text-foreground',
                                    color === c ? 'border-primary scale-110 ring-1 ring-primary/20' : 'border-border hover:border-foreground/50'
                                  )}
                                  style={swatch ? { backgroundColor: c } : c.toLowerCase() === 'clear' ? { border: '1px dashed hsl(var(--border))' } : undefined}
                                  title={c}
                                  aria-label={c}
                                >
                                  {swatch ? null : c}
                                </button>
                              );
                            })}
                          </div>
                          {renderWizardControls('color')}
                        </>
                      )}
                    </div>
                  )}

                  {/* ── Step 5: Resolution / Quality ── */}
                  {isColorSelected && processSteps.includes('resolution') && (
                    <div className={cn('step-reveal rounded-lg border p-2.5 transition-all duration-300', activeSection === 'resolution' ? 'border-primary/50 bg-primary/[0.03]' : 'border-border/70 bg-card/60', activeSection !== 'resolution' && "hidden")}>
                      <div
                        className="flex items-center justify-between cursor-pointer hover:opacity-80 select-none"
                        onClick={() => setActiveSection(activeSection === 'resolution' ? '' : 'resolution')}
                      >
                        <label className="text-xs font-bold text-foreground uppercase tracking-wider cursor-pointer">Layer height</label>
                        <div className="flex items-center gap-1.5">
                          {isResolutionSelected && precisionOptionId && (
                            <span className="text-xs font-semibold text-primary">
                              {precisionOptions?.find(o => o.id === precisionOptionId)?.name}
                            </span>
                          )}
                          <ChevronDown className={cn("h-3.5 w-3.5 text-muted-foreground transition-transform duration-200", activeSection === 'resolution' && "rotate-180 text-primary")} />
                        </div>
                      </div>
                      {activeSection === 'resolution' && (
                        <>
                          <div className="mt-2.5 animate-in fade-in slide-in-from-top-2 duration-300">
                            <select
                              value={precisionOptionId || ''}
                              onChange={(e) => {
                                onConfigChange({ precisionOptionId: e.target.value }, { skipRecalc: true });
                                setCalcResult(null);
                              }}
                              className="w-full bg-secondary/80 border border-border rounded text-[11px] p-2 text-foreground focus:ring-1 focus:ring-primary focus:border-primary outline-none"
                            >
                              {precisionOptions?.map((opt) => (
                                <option key={opt.id} value={opt.id}>
                                  {opt.name} ({opt.layerHeight}mm)
                                </option>
                              ))}
                            </select>
                          </div>
                          {renderWizardControls('resolution')}
                        </>
                      )}
                    </div>
                  )}

                  {/* ── Step 6: Density / Infill ── */}
                  {isResolutionSelected && processSteps.includes('density') && (
                    <div className={cn('step-reveal rounded-lg border p-2.5 transition-all duration-300', activeSection === 'density' ? 'border-primary/50 bg-primary/[0.03]' : 'border-border/70 bg-card/60', activeSection !== 'density' && "hidden")}>
                      <div
                        className="flex items-center justify-between cursor-pointer hover:opacity-80 select-none"
                        onClick={() => setActiveSection(activeSection === 'density' ? '' : 'density')}
                      >
                        <label className="text-xs font-bold text-foreground uppercase tracking-wider cursor-pointer">Infill</label>
                        <div className="flex items-center gap-1.5">
                          {isDensitySelected && (
                            <span className="text-xs font-semibold text-primary">
                              {infillPercent}%
                            </span>
                          )}
                          <ChevronDown className={cn("h-3.5 w-3.5 text-muted-foreground transition-transform duration-200", activeSection === 'density' && "rotate-180 text-primary")} />
                        </div>
                      </div>
                      {activeSection === 'density' && (
                        <>
                          <div className="mt-2.5 animate-in fade-in slide-in-from-top-2 duration-300">
                            <select
                              value={effectiveInfillOptionId || 'custom'}
                              onChange={(e) => {
                                const val = e.target.value;
                                if (val === 'custom') {
                                  setCustomInfillSelected(true);
                                  onConfigChange({ infillOptionId: null }, { skipRecalc: true });
                                } else {
                                  const opt = infillOptions.find((o) => o.id === val);
                                  if (opt) {
                                    setCustomInfillSelected(false);
                                    onConfigChange({ infillOptionId: opt.id, infillPercent: opt.percent }, { skipRecalc: true });
                                  }
                                }
                                setCalcResult(null);
                              }}
                              className="w-full bg-secondary/80 border border-border rounded text-[11px] p-2 text-foreground focus:ring-1 focus:ring-primary focus:border-primary outline-none"
                            >
                              {infillOptions.map((opt) => (
                                <option key={opt.id} value={opt.id}>
                                  {opt.name} ({opt.percent}%)
                                </option>
                              ))}
                              <option value="custom">Custom Infill</option>
                            </select>

                            {!effectiveInfillOptionId && (
                              <div className="space-y-0.5 mt-1.5">
                                <div className="flex justify-between text-[10px] text-muted-foreground">
                                  <span>Custom Infill:</span>
                                  <span className="font-semibold text-foreground">{infillPercent}%</span>
                                </div>
                                <input
                                  type="range"
                                  min="10"
                                  max="100"
                                  step="5"
                                  value={infillPercent}
                                  onChange={(e) => {
                                    onConfigChange({ infillPercent: parseInt(e.target.value) }, { skipRecalc: true });
                                    setCalcResult(null);
                                  }}
                                  className="w-full h-1.5 bg-secondary rounded-lg appearance-none cursor-pointer accent-primary"
                                />
                              </div>
                            )}
                            {/* Supports are automatic -- no customer toggle. */}
                            <div className="flex items-start gap-2 mt-3 pt-3 border-t border-border/40 select-none">
                              <div className="flex flex-col">
                                <span className="text-[11px] font-semibold text-foreground">Support Structures: Automatic</span>
                                <span className="text-[9px] text-muted-foreground">Added only where overhangs need them; shown in the price breakdown</span>
                              </div>
                            </div>
                          </div>
                          {renderWizardControls('density')}
                        </>
                      )}
                    </div>
                  )}

                  {/* ── Final Step: Quantity ── */}
                  {((isFDM && isDensitySelected) || (!isFDM && isColorSelected)) && processSteps.includes('quantity') && (
                    <div className={cn('step-reveal rounded-lg border p-2.5 transition-all duration-300', activeSection === 'quantity' ? 'border-primary/50 bg-primary/[0.03]' : 'border-border/70 bg-card/60', activeSection !== 'quantity' && "hidden")}>
                      <div
                        className="flex items-center justify-between cursor-pointer hover:opacity-80 select-none"
                        onClick={() => setActiveSection(activeSection === 'quantity' ? '' : 'quantity')}
                      >
                        <label className="text-xs font-bold text-foreground uppercase tracking-wider cursor-pointer">Quantity</label>
                        <div className="flex items-center gap-1.5">
                          <span className="text-xs font-semibold text-primary">×{quantity}</span>
                          <ChevronDown className={cn("h-3.5 w-3.5 text-muted-foreground transition-transform duration-200", activeSection === 'quantity' && "rotate-180 text-primary")} />
                        </div>
                      </div>
                      {activeSection === 'quantity' && (
                        <>
                          <div className="flex items-center gap-2 animate-in fade-in slide-in-from-top-2 duration-300">
                            <button
                              onClick={() => {
                                if (quantity > 1) {
                                  onConfigChange({ quantity: quantity - 1 }, { skipRecalc: true });
                                  setCalcResult(null);
                                }
                              }}
                              disabled={quantity <= 1}
                              className="h-8 w-8 rounded-lg border border-border flex items-center justify-center hover:bg-secondary disabled:opacity-50 disabled:cursor-not-allowed text-foreground font-semibold"
                            >
                              -
                            </button>
                            <input
                              type="number"
                              min="1"
                              max="999"
                              value={quantity}
                              onChange={(e) => {
                                const val = parseInt(e.target.value) || 1;
                                onConfigChange({ quantity: Math.max(1, Math.min(999, val)) }, { skipRecalc: true });
                                setCalcResult(null);
                              }}
                              className="h-8 w-14 px-2 text-center border border-border rounded-lg bg-secondary/80 text-foreground font-semibold focus:outline-none focus:ring-2 focus:ring-primary"
                            />
                            <button
                              onClick={() => { onConfigChange({ quantity: quantity + 1 }, { skipRecalc: true }); setCalcResult(null); }}
                              className="h-8 w-8 rounded-lg border border-border flex items-center justify-center hover:bg-secondary text-foreground font-semibold"
                            >
                              +
                            </button>
                          </div>
                          {renderWizardControls('quantity')}
                        </>
                      )}
                    </div>
                  )}

                  {/* Slicer estimates */}
                  {slicerResult?.slicer ? (
                    <div className="rounded-xl bg-secondary/30 border border-border/50 p-4 space-y-3 text-xs shadow-sm backdrop-blur-sm">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2 font-semibold text-primary uppercase tracking-[0.15em] text-[10px]">
                          <Sparkles className="h-4 w-4 text-primary" />
                          Print details
                        </div>
                        {slicerResult.cached ? (
                          <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 flex items-center gap-1">
                            <Zap className="h-3 w-3 text-emerald-400" />
                            Measured
                          </span>
                        ) : (
                          <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-blue-500/10 text-blue-400 border border-blue-500/20 flex items-center gap-1">
                            <Check className="h-3 w-3 text-blue-400" />
                            Measured
                          </span>
                        )}
                      </div>
                      <div className="grid grid-cols-2 gap-x-6 gap-y-3 pt-2 border-t border-border/40">
                        <div className="flex items-center gap-2 text-muted-foreground">
                          <Clock className="h-4 w-4 shrink-0 opacity-70" />
                          <span className="font-medium">Print Time:</span>
                          <span className="text-foreground font-semibold ml-auto font-mono tracking-tight text-[13px]">
                            {Math.floor(slicerResult.slicer.printTimeSeconds / 3600)}h{' '}
                            {Math.floor((slicerResult.slicer.printTimeSeconds % 3600) / 60)}m
                          </span>
                        </div>
                        <div className="flex items-center gap-2 text-muted-foreground">
                          <Scale className="h-4 w-4 shrink-0 opacity-70" />
                          <span className="font-medium">Mass:</span>
                          <span className="text-foreground font-semibold ml-auto font-mono tracking-tight text-[13px]">{slicerResult.slicer.filamentGrams.toFixed(1)}g</span>
                        </div>
                        <div className="flex items-center gap-2 text-muted-foreground">
                          <Ruler className="h-4 w-4 shrink-0 opacity-70" />
                          <span className="font-medium">Filament:</span>
                          <span className="text-foreground font-semibold ml-auto font-mono tracking-tight text-[13px]">{slicerResult.slicer.filamentMeters.toFixed(1)}m</span>
                        </div>
                        <div className="flex items-center gap-2 text-muted-foreground">
                          <Layers className="h-4 w-4 shrink-0 opacity-70" />
                          <span className="font-medium">Layers:</span>
                          <span className="text-foreground font-semibold ml-auto font-mono tracking-tight text-[13px]">{slicerResult.slicer.layers}</span>
                        </div>
                      </div>
                    </div>
                  ) : status === 'ready' && slicer ? (
                    <div className="rounded-xl bg-secondary/30 border border-border/50 p-4 space-y-3 text-xs shadow-sm backdrop-blur-sm">
                      <div className="flex items-center gap-2 font-semibold text-primary uppercase tracking-[0.15em] text-[10px]">
                        <Sparkles className="h-4 w-4 text-primary" />
                        Print details
                      </div>
                      <div className="grid grid-cols-2 gap-x-6 gap-y-3 pt-2 border-t border-border/40">
                        <div className="flex items-center gap-2 text-muted-foreground">
                          <Clock className="h-4 w-4 shrink-0 opacity-70" />
                          <span className="font-medium">Print Time:</span>
                          <span className="text-foreground font-semibold ml-auto font-mono tracking-tight text-[13px]">
                            {Math.floor(slicer.printTimeSeconds / 3600)}h {Math.floor((slicer.printTimeSeconds % 3600) / 60)}m
                          </span>
                        </div>
                        <div className="flex items-center gap-2 text-muted-foreground">
                          <Scale className="h-4 w-4 shrink-0 opacity-70" />
                          <span className="font-medium">Mass:</span>
                          <span className="text-foreground font-semibold ml-auto font-mono tracking-tight text-[13px]">{slicer.filamentGrams.toFixed(1)}g</span>
                        </div>
                      </div>
                    </div>
                  ) : status === 'ready' && !slicer && !slicerResult ? (
                    // Upload doesn't slice (removed 2026-09-10, one real slice
                    // at Calculate), so there is never a preview before the
                    // first Calculate. This used to say "Slicer Preview
                    // Unavailable ... a temporary slicer issue" on every part
                    // of every upload (found 2026-10-23).
                    <p className="text-xs text-muted-foreground" data-testid="slice-after-calculate">
                      Print time and weight come from a real slice when you calculate the price.
                    </p>
                  ) : null}

                  {/* Calculate button */}
                  {(!rawFile && !thumbnailUrl) ? (
                    <div className="w-full flex flex-col items-center justify-center gap-2 rounded-lg px-4 py-3 bg-red-500/10 border border-red-500/20 text-xs">
                      <AlertCircle className="h-4 w-4 text-red-400" />
                      <p className="text-red-400 text-center leading-relaxed">
                        We need this file again. <br />
                        Please click the trash icon and upload a fresh file.
                      </p>
                    </div>
                  ) : (
                    <>
                      {status === 'needs_recalculation' && (
                        <div className="mb-3 w-full flex flex-col items-center justify-center gap-2 rounded-lg px-4 py-3 bg-amber-500/10 border border-amber-500/20 text-xs">
                          <AlertTriangle className="h-4 w-4 text-amber-700 dark:text-amber-400" />
                          <p className="text-amber-800 dark:text-amber-400 text-center leading-relaxed">
                            This part's geometry data is missing. <br />
                            Please click Recalculate to restore it, or re-upload the file.
                          </p>
                        </div>
                      )}
                      <button
                        id={`btn-calculate-${id}`}
                        onClick={handleCalculateClick}
                        disabled={isCalculating || activeSection !== 'quantity' || !fullWizardSteps.every(isStepValid)}
                        className={cn(
                          'w-full flex items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold transition-all duration-200',
                          !isCalculating && activeSection === 'quantity' && fullWizardSteps.every(isStepValid)
                            ? 'bg-primary hover:bg-primary/90 text-primary-foreground shadow-lg hover:shadow-[0_0_15px_rgba(239,68,68,0.4)]'
                            : 'bg-secondary border border-border text-muted-foreground cursor-not-allowed'
                        )}
                      >
                        {isCalculating ? (
                          <>
                            <Loader2 className="h-4 w-4 animate-spin" />
                            Analyzing &amp; Calculating…
                          </>
                        ) : (activeSection !== 'quantity' || !fullWizardSteps.every(isStepValid)) ? (
                          <>
                            <AlertCircle className="h-4 w-4" />
                            Complete Configuration
                          </>
                        ) : calcResult ? (
                          <>
                            <RefreshCw className="h-4 w-4" />
                            Recalculate
                          </>
                        ) : (
                          <>
                            <Calculator className="h-4 w-4" />
                            Calculate Price
                          </>
                        )}
                      </button>

                      {/* Confirm & Calculate dialog ─────────────────────────────
                          Shows a config summary for the customer to review before
                          the slicer-service call is fired. Config is locked for the
                          duration of the in-flight call (isCalculating === true). */}
                      <AlertDialog open={showConfirmDialog} onOpenChange={setShowConfirmDialog}>
                        <AlertDialogContent className="bg-card border-border text-foreground shadow-elevated rounded-2xl max-w-md">
                          <AlertDialogHeader>
                            <AlertDialogTitle className="text-foreground text-base">
                              Confirm Configuration
                            </AlertDialogTitle>
                            <AlertDialogDescription className="text-muted-foreground text-sm">
                              Review your settings before calculating price. All inputs will be locked while the calculation is in progress.
                            </AlertDialogDescription>
                          </AlertDialogHeader>

                          {/* Config summary */}
                          <div className="my-2 rounded-lg border border-border bg-secondary/40 divide-y divide-border/50 text-sm">
                            {[
                              { label: 'Material', value: materialName },
                              { label: 'Process', value: selectedProcessKey ?? '—' },
                              { label: 'Infill', value: `${infillPercent}%` },
                              { label: 'Layer Height', value: (() => { const opt = precisionOptions?.find(o => o.id === precisionOptionId); return opt ? `${opt.layerHeight} mm` : `${precisionId === '1' ? '0.3' : precisionId === '3' ? '0.1' : '0.2'} mm`; })() },
                              { label: 'Quantity', value: String(quantity) },
                              ...(appliedOrientation ? [{ label: 'Orientation', value: `X ${appliedOrientation[0]}° Y ${appliedOrientation[1]}° Z ${appliedOrientation[2]}°` }] : []),
                            ].map(({ label, value }) => (
                              <div key={label} className="flex items-center justify-between px-3 py-2">
                                <span className="text-muted-foreground">{label}</span>
                                <span className="font-medium text-foreground font-mono text-xs">{value}</span>
                              </div>
                            ))}
                          </div>

                          <AlertDialogFooter className="gap-2">
                            <AlertDialogCancel
                              className="border-border hover:bg-secondary text-foreground bg-transparent rounded-xl"
                              onClick={() => setShowConfirmDialog(false)}
                            >
                              Edit Config
                            </AlertDialogCancel>
                            <AlertDialogAction
                              className="bg-primary hover:bg-primary/90 text-primary-foreground rounded-xl shadow-sm"
                              onClick={() => {
                                setShowConfirmDialog(false);
                                handleCalculate();
                              }}
                            >
                              <Calculator className="h-4 w-4 mr-2" />
                              Confirm & Calculate
                            </AlertDialogAction>
                          </AlertDialogFooter>
                        </AlertDialogContent>
                      </AlertDialog>

                      {/* Error */}
                      {calcError && (
                        <div className="flex items-start gap-2 rounded-lg bg-red-500/10 border border-red-500/20 p-2.5 text-xs">
                          <AlertCircle className="h-3.5 w-3.5 text-red-400 shrink-0 mt-0.5" />
                          <p className="text-red-400 leading-relaxed">{calcError}</p>
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>
            )}

            {/* Analyzing / Error state when step=done but status not ready */}
            {step === 'done' && !isReady && (
              <div className="flex flex-col items-center justify-center flex-1 p-8 gap-2">
                {status === 'analyzing' && (
                  <>
                    <Loader2 className="h-8 w-8 text-primary animate-spin" />
                    <p className="text-sm text-muted-foreground">Analyzing file…</p>
                  </>
                )}
                {status === 'error' && (
                  <p className="text-sm text-red-500 dark:text-red-400">We couldn't read this file. Check it's a valid STL and upload it again.</p>
                )}
              </div>
            )}
          </div>

          {/* ── Footer: Price + Place Order / Get Help ─── */}
          {step === 'done' && isReady && (
            <div className="mt-auto border-t border-border bg-card/90">
                  {/* Price breakdown mini-panel */}
                  {calcResult && (
                    <div className="w-full bg-secondary/20 border-b border-border/50 px-4 py-3 text-xs">
                      <div
                        className="flex items-center justify-between cursor-pointer select-none -mx-2 -my-1 p-2 rounded-md hover:bg-white/5 transition-colors"
                        onClick={() => setIsPriceBreakdownExpanded(!isPriceBreakdownExpanded)}
                      >
                        <div className="text-[10px] uppercase tracking-wider text-muted-foreground font-semibold">Price Breakdown</div>
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-bold text-emerald-400 text-xs">₹{calcResult.unit_price.toFixed(2)}</span>
                          <ChevronDown className={cn("h-4 w-4 text-muted-foreground transition-transform", isPriceBreakdownExpanded ? "rotate-180" : "")} />
                        </div>
                      </div>
                      
                      {isPriceBreakdownExpanded && (
                        <div className="pt-2 mt-2 border-t border-white/5 space-y-1.5">
                      {/* No "Machine" row here, deliberately — resolvedMachine is
                      staff-only (the backend never sends it to a customer/guest
                      caller at all, see pricing.py's _is_staff_caller) and this
                      component is customer-only (only ever mounted from
                      CustomerHomePage.tsx). Which machine actually produces a
                      part is shop-floor detail, not something a customer needs. */}
                      <div className="flex justify-between text-muted-foreground">
                        <span>Base Material</span>
                        <span className="font-mono text-foreground">₹{calcResult.material_cost.toFixed(2)}</span>
                      </div>
                      {calcResult.support_cost > 0 ? (
                        <div className="flex justify-between text-muted-foreground">
                          <span>
                            Supports (added automatically)
                            {/* grams/minutes only from a real FDM slice; SLA/DLP price supports from their process model */}
                            {!!calcResult.supportGrams && calcResult.supportTimeSeconds != null && (
                              <span className="block text-[10px]">
                                {calcResult.supportGrams.toFixed(1)} g · {Math.round(calcResult.supportTimeSeconds / 60)} min
                              </span>
                            )}
                          </span>
                          <span className="font-mono text-foreground">₹{calcResult.support_cost.toFixed(2)}</span>
                        </div>
                      ) : calcResult.supportsRequired === false && (
                        <div className="flex justify-between text-muted-foreground">
                          <span>Supports</span>
                          <span className="text-foreground">None needed</span>
                        </div>
                      )}
                      {calcResult.machineTime_price > 0 && (
                        <div className="flex justify-between text-muted-foreground">
                          <span>Printing Cost</span>
                          <span className="font-mono text-foreground">₹{calcResult.machineTime_price.toFixed(2)}</span>
                        </div>
                      )}
                      {calcResult.post_processing_cost > 0 && (
                        <div className="flex justify-between text-muted-foreground">
                          <span>Finishing & Setup</span>
                          <span className="font-mono text-foreground">₹{calcResult.post_processing_cost.toFixed(2)}</span>
                        </div>
                      )}
                      {/* No "Margin" row here, deliberately — same staff-only
                      reasoning as the Machine row above. A customer sees the
                      cost components (material/support/printing/finishing)
                      and the final price, never the shop's own markup. */}
                      {calcResult.charges?.map((charge, i) => (
                        <div key={i} className="flex justify-between text-muted-foreground">
                          <div className="flex flex-col">
                            <span>{charge.label}</span>
                            {charge.description && <span className="text-[10px] text-muted-foreground/70">{charge.description}</span>}
                          </div>
                          <span className="font-mono text-foreground">₹{charge.amount.toFixed(2)}</span>
                        </div>
                      ))}
                      <div className="flex justify-between text-emerald-700 dark:text-emerald-400 font-semibold pt-1 border-t border-border/50">
                        <span>Unit Price</span>
                        <span className="font-mono">₹{calcResult.unit_price.toFixed(2)}</span>
                      </div>
                        </div>
                      )}
                    </div>
                  )}
              {/* Stale price: kept visible, never presented as current (#343) */}
              {!calcResult && !propTotalPrice && previousTotalPrice ? (
                <div className="px-4 py-2.5 bg-amber-500/5 border-t border-amber-500/20 flex items-center justify-between" data-testid="previous-price">
                  <span className="text-[11px] text-amber-700 dark:text-amber-400">
                    Settings changed · recalculate for the new price
                  </span>
                  <span className="font-mono text-xs text-muted-foreground line-through">
                    ₹{previousTotalPrice.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                  </span>
                </div>
              ) : null}
              {/* Price row */}
              {calcResult && (
                <div
                  className={cn(
                    'px-4 py-2.5 transition-all duration-300',
                    isCalculating
                      ? 'bg-primary/10 shadow-[inset_0_0_0_1px_rgba(var(--primary-rgb),0.2)]'
                      : 'bg-secondary/40'
                  )}
                >
                  <div className="flex items-center justify-between">
                    <span className="text-[10px] uppercase tracking-wide text-emerald-700 dark:text-emerald-400 font-bold">Calculated Price</span>
                    {slicerResult ? (
                      slicerResult.cached ? (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 flex items-center gap-1">
                          <Zap className="h-3 w-3" />
                          Measured
                        </span>
                      ) : (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-blue-500/10 text-blue-400 border border-blue-500/20 flex items-center gap-1">
                          <Check className="h-3 w-3" />
                          Measured
                        </span>
                      )
                    ) : (
                      <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-500/10 text-amber-700 dark:text-amber-400 border border-amber-500/20">
                        Price
                      </span>
                    )}
                  </div>
                  <div className="flex items-end gap-3 mt-0.5">
                    <span className="font-mono text-[28px] leading-none font-semibold tracking-tight text-foreground">
                      ₹{animatedTotal.toLocaleString('en-IN', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}
                    </span>
                    <span className="text-[11px] text-muted-foreground font-medium pb-1">
                      ₹{animatedUnit.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} / part
                    </span>
                  </div>
                </div>
              )}

              {/* DFM Verdict Banners */}
              {isDfmPreCalcFail && (
                <div className="px-4 py-2 bg-red-500/10 border-t border-red-500/20 flex items-center gap-2">
                  <AlertTriangle className="h-3.5 w-3.5 text-red-500 dark:text-red-400 shrink-0" />
                  <p className="text-xs text-red-600 dark:text-red-400">
                    This part may not print well as designed (printability score {dfmScore}/100). An engineer will review it when you continue.
                  </p>
                </div>
              )}

              {calcResult && (
                <>
                  {/* Block Banner — gated on the real, material-aware
                      Calculate-time verdict only. Previously this also
                      fired on `isDfmFail` (the stale upload-time badge,
                      computed once before any material was picked, against
                      generic 45°/2mm thresholds) — so a part that had since
                      passed the accurate Calculate-time check could still
                      show "Auto-Quote Blocked" and disable Confirm below.
                      See Confirm's `disabled` condition for the matching fix. */}
                  {calcResult.dfmVerdict === 'block' && (
                    <div className="px-4 py-2 bg-red-500/10 border-t border-red-500/20 flex items-start gap-2">
                      <AlertTriangle className="h-4 w-4 text-red-500 dark:text-red-400 shrink-0 mt-0.5" />
                      <div className="text-xs text-red-600 dark:text-red-400 flex-1">
                        <p className="font-semibold text-red-700 dark:text-red-300">We can't price this part automatically</p>
                        <p>An engineer will review it when you continue.</p>
                        {calcResult.fitReport && calcResult.fitReport.filter(v => v.action === 'block').map((v, idx) => (
                          <p key={idx} className="mt-0.5 text-[10px] opacity-90">• {checkReason(v)}</p>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Consult Banner */}
                  {calcResult.dfmVerdict === 'consult' && (
                    <div className="px-4 py-2 bg-amber-500/10 border-t border-amber-500/20 flex items-start gap-2">
                      <HelpCircle className="h-4 w-4 text-amber-700 dark:text-amber-400 shrink-0 mt-0.5" />
                      <div className="text-xs text-amber-900 dark:text-amber-400 flex-1">
                        <p className="font-semibold text-amber-950 dark:text-amber-300">
                          {calcResult.fitReport?.some(v => v.code === 'DFM_TRIANGLE_LIMIT')
                            ? 'Complex Model — Engineering Review Required'
                            : 'Manual Review Required'}
                        </p>
                        <p>
                          {calcResult.fitReport?.some(v => v.code === 'DFM_TRIANGLE_LIMIT')
                            ? 'This model is very detailed, so our engineers will check it before production.'
                            : 'This part needs an engineer to look at it. It goes to our engineers for review when you continue.'}
                        </p>
                        {calcResult.fitReport && calcResult.fitReport.filter(v => v.action === 'consult').map((v, idx) => (
                          <p key={idx} className="mt-0.5 text-[10px] opacity-90">• {checkReason(v)}</p>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Warn / Surcharge Banner */}
                  {(calcResult.dfmVerdict === 'warn' || calcResult.dfmVerdict === 'surcharge') && (
                    <div className="px-4 py-2 bg-amber-500/10 border-t border-amber-500/20 flex items-start gap-2">
                      <AlertCircle className="h-4 w-4 text-amber-700 dark:text-amber-400 shrink-0 mt-0.5" />
                      <div className="text-xs text-amber-900 dark:text-amber-400 flex-1">
                        <p className="font-semibold text-amber-950 dark:text-amber-300">Printability notes</p>
                        <p>This design has minor issues but can be printed.</p>
                        {calcResult.fitReport && calcResult.fitReport.filter(v => v.action === 'warn' || v.action === 'surcharge').map((v, idx) => (
                          <p key={idx} className="mt-0.5 text-[10px] opacity-90">• {checkReason(v)}{v.action === 'surcharge' ? ' (extra charge added)' : ''}</p>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Split-Plan Notice for Oversized Parts */}
                  {calcResult.fitReport?.some(v => v.check === 'oversize') && (
                    <div className="px-4 py-2 bg-blue-500/10 border-t border-blue-500/20 flex items-start gap-2">
                      <Layers className="h-4 w-4 text-blue-400 shrink-0 mt-0.5" />
                      <div className="text-xs text-blue-400 flex-1">
                        <p className="font-semibold">Oversized Part (Split-Plan)</p>
                        <p>This part exceeds the selected machine's build volume. It will be printed in multiple sections and joined (joining included).</p>
                      </div>
                    </div>
                  )}
                </>
              )}

              {/* Action buttons (hidden when the page owns the actions, #343) */}
              {!hideOrderActions && (
              <div className="grid grid-cols-2 border-t border-border">
                {/* Confirm */}
                {(() => {
                  // Merged from two independent fixes: #163's isConfirmLoading
                  // spinner state (real UX during the in-flight request) and
                  // #173/#174's isItemHelpRequested gate (a part already
                  // flagged for manual review can't be confirmed until staff
                  // clears it) -- neither should drop the other, they gate
                  // different concerns.
                  const isItemHelpRequested = Boolean(propIsHelpRequested || isHelpRequested);
                  const isConfirmDisabled = isConfirmLoading || !calcResult || calcResult.dfmVerdict === 'block' || calcResult.dfmVerdict === 'consult';
                  return (
                    <button
                      id={`btn-confirm-${id}`}
                      onClick={onPlaceOrder}
                      // Gated on the real, material-aware Calculate-time DFM
                      // verdict only. Previously this also included `isDfmFail`
                      // — a badge computed once at upload time against generic
                      // 45°/2mm thresholds, before any material was even
                      // selected, that never refreshes — so a part the accurate
                      // Calculate-time check had already passed could still be
                      // blocked here by a stale score. The upload-time badge
                      // stays visible elsewhere (the pre-calc banner above) as
                      // early, advisory feedback; it no longer gates Confirm.
                      disabled={isConfirmDisabled}
                      title={
                        calcResult?.dfmVerdict === 'block'
                          ? "We can't price this part automatically. An engineer will review it."
                          : calcResult?.dfmVerdict === 'consult'
                            ? 'This part needs an engineer to review it.'
                            : undefined
                      }
                      className={cn(
                        'flex items-center justify-center gap-2 py-3 text-sm font-semibold transition-all border-r border-border',
                        !isConfirmDisabled
                          ? 'bg-emerald-600 hover:bg-emerald-500 text-white shadow-sm'
                          : 'bg-secondary text-muted-foreground cursor-not-allowed'
                      )}
                    >
                      {isConfirmLoading ? (
                        <>
                          <Loader2 className="h-4 w-4 animate-spin" />
                          Confirming...
                        </>
                      ) : (
                        <>
                          <Check className="h-4 w-4" />
                          Confirm
                        </>
                      )}
                    </button>
                  );
                })()}

                {/* Get Help */}
                {(() => {
                  const isItemHelpRequested = Boolean(propIsHelpRequested || isHelpRequested);
                  return (
                    <button
                      onClick={handleGetHelpClick}
                      disabled={isHelpLoading || isItemHelpRequested}
                      className={cn(
                        'flex items-center justify-center gap-2 py-3 text-sm font-semibold transition-all',
                        isHelpLoading
                          ? 'bg-amber-600/10 text-amber-500/50 cursor-not-allowed border-amber-600/10'
                          : isItemHelpRequested
                            ? 'bg-amber-500/10 border-amber-500/20 text-amber-700 dark:text-amber-400 cursor-default font-medium'
                            : 'bg-amber-600/20 hover:bg-amber-600/30 text-amber-800 dark:text-amber-400 border-amber-600/20 hover:shadow-[0_0_12px_rgba(217,119,6,0.2)]'
                      )}
                    >
                      {isHelpLoading ? (
                        <>
                          <Loader2 className="h-4 w-4 animate-spin text-amber-700 dark:text-amber-500" />
                          Submitting...
                        </>
                      ) : isItemHelpRequested ? (
                        <>
                          <Check className="h-4 w-4 text-amber-700 dark:text-amber-400" />
                          Engineer asked
                        </>
                      ) : (
                        <>
                          <HelpCircle className="h-4 w-4" />
                          Ask an engineer
                        </>
                      )}
                    </button>
                  );
                })()}
              </div>
              )}
            </div>
          )}
        </div>

      </div>

      {/* Auth Modal for Guest Flow */}
      <AuthModal
        open={isAuthModalOpen}
        onOpenChange={setIsAuthModalOpen}
        onSuccess={handleAuthSuccess}
        title={authModalTitle}
        description={authModalDescription}
      />

      {/* Get Help Modal displaying STL details and description field */}
      <GetHelpModal
        open={isHelpModalOpen}
        onOpenChange={setIsHelpModalOpen}
        onSubmit={async (description) => {
          await onGetHelp(description);
          setIsHelpRequested(true);
        }}
        isLoading={isHelpLoading}
        partDetails={{
          id,
          fileName: name,
          processName: activeProcessDef?.label || 'FDM',
          materialName: selectedMaterial?.name || 'PLA',
          color,
          infillPercent,
          quantity,
          boundingBox,
          volumeMm3,
          totalPrice: displayTotal,
          unitPrice: displayUnit,
          dfmScore,
          triangleCount: triangleCount ?? (typeof calcResult?.geometry?.triangleCount === 'number' ? calcResult.geometry.triangleCount : undefined),
          isWatertight: isManifold,
          complexityReason: calcResult?.fitReport?.some((v: any) => v.code === 'DFM_TRIANGLE_LIMIT') ? 'DFM_TRIANGLE_LIMIT' : undefined,
        }}
      />
    </div>
  );
}
