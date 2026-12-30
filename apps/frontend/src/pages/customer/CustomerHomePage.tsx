import { useState, useCallback, useRef, useEffect, useMemo } from 'react';
import { useReviewBeforePayment } from '@/lib/checkoutMode';
import { projectDisplayName } from '@/lib/projectName';
import { toast } from '@/hooks/use-toast';
import { GetHelpModal } from '@/components/customer/GetHelpModal';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { adoptStoredUrl } from '@/lib/storedUpload';
import { useAllReferenceData } from '@/hooks/useReferenceData';
import { useProjectStore } from '@/store/projectStore';
import { buildProjectDropdownOptions } from '@/lib/projectDropdownUtils';
import type { AnalyzedFile } from '@/types/customer';
import { InlinePartCard } from '@/components/parts/InlinePartCard';
import { PartLine } from '@/components/parts/PartLine';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import {
  Upload,
  FileText,
  Loader2,
  FolderOpen,
  FolderPlus,
  ArrowRight,
  Calendar,
  Package,
  ChevronLeft,
  ChevronRight,
  X,
  Trash2,
  HelpCircle,
  Check,
  AlertTriangle,
  SlidersHorizontal,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { analyzeSTLFile } from '@/lib/stlAnalyzer';
import { analyzeLargeStlFile } from '@/lib/stlHeader';
import { useUploadConfig } from '@/hooks/useUploadConfig';
import { LARGE_FILE_MESSAGE, LARGE_FILE_PREVIEW_BYTES, autoPriceNote, fileTooLargeMessage, filesTooLargeMessage, maxUploadBytes } from '@/lib/uploadLimits';
import { uploadFiles, getAuthHeaders, extractErrorMessage } from '@/lib/api';
import { LocalFileCache } from '@/lib/blobRegistry';
import { PROCESS_LABELS, type ProcessKey } from '@/lib/applicationMapping';
import { getMaterialsForProcess, type ProcessId } from '@/lib/processConfig';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';

const ACCEPTED_EXTENSIONS = ['.stl'];
const COMING_SOON_EXTENSIONS = ['.step', '.stp', '.3mf', '.obj', '.iges', '.igs'];
const MAX_FILES = 50;

interface FileWithStatus {
  id: string;
  file: File;
  status: 'pending' | 'analyzing' | 'ready' | 'error' | 'duplicate';
  error?: string;
  analyzed?: AnalyzedFile;
  progress: number;
}

/** Pending dialog state: new files want to know if they should join the existing project */
interface PendingDialogState {
  /** The newly analyzed files that triggered the dialog */
  incomingAnalyzed: AnalyzedFile[];
}

// Defensive guard against duplicate ids reaching currentJob.items — e.g. from
// project data saved before the projects.py PATCH race fix, or stale local
// project storage. Keeps the first occurrence so an already-hydrated item
// (with rawFile/pricing) isn't dropped in favor of a bare reconstruction.
function dedupeById<T extends { id: string }>(items: T[]): T[] {
  const seen = new Set<string>();
  return items.filter((item) => {
    if (seen.has(item.id)) return false;
    seen.add(item.id);
    return true;
  });
}

export type ItemGroup = 'ready' | 'review' | 'pricing';
export type ProjectItemGroup = 'configuring' | 'ready' | 'review';

export function normalizeScore(score?: number): number | undefined {
  if (score === undefined || score === null) return undefined;
  return score <= 1 ? Math.round(score * 100) : Math.round(score);
}

export function getProjectItemGroup(pricing?: { dfmVerdict?: string; dfmScore?: number }): ProjectItemGroup {
  const verdict = pricing?.dfmVerdict;

  if (!verdict) {
    return 'configuring';
  }

  if (verdict === 'consult' || verdict === 'block') {
    return 'review';
  }

  if (
    verdict === 'pass' ||
    verdict === 'warn' ||
    verdict === 'surcharge'
  ) {
    return 'ready';
  }

  return 'configuring';
}

export function classifyJobItem(item: any): ItemGroup {
  // The server refused to price this geometry automatically (e.g. a mesh too
  // complex to slice): it can never become "ready" on its own, so it goes to
  // engineers instead of blocking Continue for the whole project (#343).
  if (item.config?.reviewReason) return 'review';
  // The customer asked an engineer about it (#379): it goes in the review
  // submission with their question, priced or not.
  if (item.config?.askedEngineer) return 'review';
  if (
    item.file?.analysisStatus === 'needs_recalculation' ||
    item.file?.analysisStatus === 'analyzing' ||
    !item.pricing ||
    item.pricing.totalPrice === undefined
  ) {
    return 'pricing';
  }

  // Grouping follows the server's material-aware verdict only, the same rule
  // checkout enforces (#343). A score is shown, never used to group: a part
  // the server lets through (pass/warn/surcharge) is orderable whatever its
  // score.
  if (item.file?.analysisStatus === 'error') return 'review';
  // A price without a server verdict or quote line (e.g. restored from an old
  // saved project) can't be ordered: it needs a fresh Calculate, not engineers.
  if (!item.pricing.dfmVerdict || !item.pricing.quoteLineId) return 'pricing';

  const group = getProjectItemGroup(item.pricing);
  if (group === 'ready') return 'ready';
  // consult / block: engineers decide.
  return 'review';
}

// A geometry refusal in plain language, e.g. "This mesh is not watertight and
// has 309,223 triangles, above the 20,000-triangle limit ..." ->
// "Couldn't be priced automatically: the mesh has gaps and is very detailed
// (309,223 triangles)".
// The server's words for a part DFM blocks (quote_calculation.py
// DFM_BLOCKED_MESSAGE): it is not sliced and goes to an engineer.
export const DFM_BLOCKED_MESSAGE = "This part needs an engineer's review before we can price it.";

export function friendlyReviewReason(reason: string): string {
  if (reason === LARGE_FILE_MESSAGE || reason === DFM_BLOCKED_MESSAGE) return reason;
  const triangles = reason.match(/([\d,]+) triangles/)?.[1];
  const count = triangles ? ` (${triangles} triangles)` : '';
  if (/not watertight/i.test(reason)) return `Couldn't be priced automatically: the mesh has gaps and is very detailed${count}`;
  if (/triangle/i.test(reason)) return `Couldn't be priced automatically: the mesh is very detailed${count}`;
  if (/too long to slice/i.test(reason)) return "Couldn't be priced automatically: slicing it takes too long with these settings";
  if (/took too long to process/i.test(reason) || /CuraEngine did not finish/i.test(reason)) {
    return "This model took too long to process. Our engineers will review it.";
  }
  let first = reason.split(/(?<=\.)\s| — /)[0].trim();
  first = first.replace(/Command:.*$/is, '').replace(/\/tmp\/[^\s]+/g, 'model file').trim();
  return `Couldn't be priced automatically: ${first}`;
}

export function extractDfmReasons(item: any): string[] {
  const question = item.config?.customerNote ? [`Your question: ${item.config.customerNote}`] : [];
  if (item.config?.reviewReason) return [...question, friendlyReviewReason(item.config.reviewReason)];
  const reasons: string[] = [...question];
  // The server's own consult/block reasons from Calculate (fitReport).
  const serverReasons = item.pricing?.dfmReasons;
  if (Array.isArray(serverReasons)) reasons.push(...serverReasons.filter(Boolean).slice(0, 3));
  const verdict = item.pricing?.dfmVerdict;
  const score = normalizeScore(item.pricing?.dfmScore ?? item.file?.dfm?.printability_score);
  const dfm = item.file?.dfm;

  if (verdict === 'block') {
    reasons.push(DFM_BLOCKED_MESSAGE);
  }
  if (dfm?.thin_wall && dfm.thin_wall.thin_wall_percentage > 0) {
    reasons.push(`Thin walls detected (${dfm.thin_wall.thin_wall_percentage.toFixed(1)}% of surface)`);
  }
  if (dfm?.overhang && dfm.overhang.overhang_percentage > 15) {
    reasons.push(`Significant overhangs detected (${dfm.overhang.overhang_percentage.toFixed(1)}% requiring support)`);
  }
  if (dfm?.manifold?.is_manifold === false) {
    reasons.push('The mesh has holes or broken surfaces');
  }
  if (reasons.length === 0) {
    reasons.push('This geometry requires engineering review before manufacturing');
  }
  return reasons;
}

export default function CustomerHomePage() {
  const navigate = useNavigate();
  const {
    currentJob,
    addFilesToJob,
    removeFileFromJob,
    updateItemConfig,
    calculateItemPricing,
    addToCart,
    updateItemPricing,
    updateFileInJob,
    swapFileIdInJob,
  } = useCustomerJobStore();

  const jobItems = currentJob?.items || [];

  const {
    materials,
    processes,
    infillOptions: rawInfillOptions,
    precisionOptions: rawPrecisionOptions,
    isLoading: refDataLoading,
    isError: refDataError,
  } = useAllReferenceData();

  const infillOptions = useMemo(
    () => rawInfillOptions.map((o) => ({ id: o.id, name: o.name, percent: o.percent })),
    [rawInfillOptions]
  );
  const precisionOptions = useMemo(
    () => rawPrecisionOptions.map((o) => ({ id: o.id, name: o.name, layerHeight: o.layerHeight })),
    [rawPrecisionOptions]
  );
  const configsLoaded = !refDataLoading && !refDataError;
  const {
    projects,
    addProject,
    updateProject,
    removeProject,
    syncToBackend,
    activeSessionProjectId,
    setActiveSessionProject,
    fetchProjectFromBackend,
    patchBackend,
  } = useProjectStore();

  const projectOptions = useMemo(() => buildProjectDropdownOptions(projects), [projects]);

  const activeProj = activeSessionProjectId ? projects.find((p) => p.id === activeSessionProjectId) : null;
  const projectStatus = activeProj?.status;

  // Reference data (materials/processes/infill/precision) is fetched once
  // at the App root (App.tsx) — no need to re-fetch here, it was firing
  // the same 6 GET requests a second time on every home page mount.

  const [searchParams] = useSearchParams();
  const selectedItemId = searchParams.get('selectedItemId');

  const [pendingUnanalyzedFiles, setPendingUnanalyzedFiles] = useState<File[]>([]);
  const [isUploadPromptOpen, setIsUploadPromptOpen] = useState(false);
  const [isLoadingProject, setIsLoadingProject] = useState(false);
  const [selectedPromptOption, setSelectedPromptOption] = useState<'existing' | 'new'>('existing');
  const [targetProjectId, setTargetProjectId] = useState<string>('');
  const [newProjectName, setNewProjectName] = useState<string>('');

  const [pendingRenameFiles, setPendingRenameFiles] = useState<File[]>([]);
  const [isRenamePromptOpen, setIsRenamePromptOpen] = useState(false);
  const [renameValues, setRenameValues] = useState<Record<string, string>>({});

  const [files, setFiles] = useState<FileWithStatus[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const [isProcessing, setIsProcessing] = useState(false);
  const [enteringCardIds, setEnteringCardIds] = useState<Set<string>>(new Set());
  const [active3DId, setActive3DId] = useState<string | null>(null);
  const [selectedForBulk, setSelectedForBulk] = useState<Set<string>>(new Set());
  const [currentPage, setCurrentPage] = useState(1);
  const [isPlacingOrder, setIsPlacingOrder] = useState(false);
  const [confirmingItemId, setConfirmingItemId] = useState<string | null>(null);
  const [helpRequestedItemIds, setHelpRequestedItemIds] = useState<Set<string>>(new Set());
  const [isSubmittingProject, setIsSubmittingProject] = useState(false);
  const [isContinueDialogOpen, setIsContinueDialogOpen] = useState(false);
  // ✎ on a part line re-opens its full card; null = every priced part collapsed.
  const [expandedItemId, setExpandedItemId] = useState<string | null>(null);
  // Part whose "Ask an engineer" question box is open (#379).
  const [askEngineerItemId, setAskEngineerItemId] = useState<string | null>(null);
  // Part lines are ticked by default; this holds the ones the customer unticked.
  const [excludedItemIds, setExcludedItemIds] = useState<Set<string>>(new Set());
  const [committedGroupMap, setCommittedGroupMap] = useState<Record<string, ItemGroup>>({});
  const ITEMS_PER_PAGE = 10;

  // ── Sync committed groups to prevent UI jumping during editing/recalculation ──
  useEffect(() => {
    setCommittedGroupMap((prev) => {
      let changed = false;
      const next = { ...prev };
      for (const item of jobItems) {
        if (!next[item.id]) {
          const g = classifyJobItem(item);
          if (g !== 'pricing') {
            next[item.id] = g;
            changed = true;
          }
        }
      }
      const currentIds = new Set(jobItems.map((i) => i.id));
      for (const id of Object.keys(next)) {
        if (!currentIds.has(id)) {
          delete next[id];
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [jobItems]);

  // ── Derived grouped items sorted by DFM score descending (non-mutating) ──
  const { readyItems, reviewItems, pricingItems } = useMemo(() => {
    const ready: typeof jobItems = [];
    const review: typeof jobItems = [];
    const pricing: typeof jobItems = [];

    for (const item of jobItems) {
      const rawGroup = classifyJobItem(item);
      const committed = committedGroupMap[item.id];

      let group = rawGroup;
      // Keep a part in place only while it is open for editing, so it doesn't
      // jump away under the customer's cursor. Once closed, a part whose price
      // went stale moves to "Still configuring" (#343): it used to stay pinned
      // under "Ready" for good, unpriced but orderable.
      if (rawGroup === 'pricing' && committed && (committed === 'ready' || committed === 'review') && expandedItemId === item.id) {
        group = committed;
      }

      if (group === 'ready') ready.push(item);
      else if (group === 'review') review.push(item);
      else pricing.push(item);
    }

    const getScore = (i: (typeof jobItems)[0]) =>
      normalizeScore(i.pricing?.dfmScore ?? i.file.dfm?.printability_score) ?? 0;

    const sortedReady = [...ready].sort((a, b) => getScore(b) - getScore(a));
    const sortedReview = [...review].sort((a, b) => getScore(b) - getScore(a));
    const sortedPricing = [...pricing];

    return {
      readyItems: sortedReady,
      reviewItems: sortedReview,
      pricingItems: sortedPricing,
    };
  }, [jobItems, committedGroupMap, expandedItemId]);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const geometryHashes = useRef<Set<string>>(new Set());
  // Up to 300 MB with direct uploads on (backend DIRECT_UPLOAD_ENABLED),
  // today's cap otherwise.
  const uploadConfig = useUploadConfig();
  const maxFileBytes = maxUploadBytes(uploadConfig);
  const previousItemIdsRef = useRef<string[]>([]);

  // ── Set default target project ID when prompt opens ──────────
  useEffect(() => {
    if (isUploadPromptOpen) {
      if (projectOptions.length === 0) {
        setSelectedPromptOption('new');
        setTargetProjectId('');
      } else {
        const matchingOpt =
          projectOptions.find((opt) => opt.id === targetProjectId) ||
          projectOptions.find((opt) => opt.id === currentJob?.id) ||
          projectOptions.find((opt) => opt.id === activeSessionProjectId) ||
          projectOptions[0];
        setTargetProjectId(matchingOpt ? matchingOpt.id : '');
      }
    }
  }, [isUploadPromptOpen, projectOptions, activeSessionProjectId, currentJob?.id]);

  // ── Scroll to selected item if query param matches ───────────
  useEffect(() => {
    if (selectedItemId && jobItems.some((item) => item.id === selectedItemId)) {
      const el = document.getElementById(`part-card-${selectedItemId}`);
      if (el) {
        const timer = setTimeout(() => {
          el.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }, 300);
        return () => clearTimeout(timer);
      }
    }
  }, [selectedItemId, jobItems]);

  // ── Add files to existing project ────────────────────────────
  const handleAddFilesToExistingProject = (filesToAdd: AnalyzedFile[], selectedProjId: string) => {
    const proj = projects.find((p) => p.id === selectedProjId);
    if (!proj) return;

    setActiveSessionProject(selectedProjId);

    const currentJob = useCustomerJobStore.getState().currentJob;
    const reconstructedItems = (currentJob?.id === selectedProjId)
      ? currentJob.items
      : proj.items.map((item) => {
        const mat = materials.find((m) => m.name === item.materialName);
        const vol = item.volumeMm3 || 0;
        const bb = item.boundingBox || [0, 0, 0];
        const tri = item.triangleCount || 0;
        const hasUsableGeometry = vol > 0 && tri > 0 && (bb[0] > 0 || bb[1] > 0 || bb[2] > 0);
        
        return {
          id: item.id || crypto.randomUUID(),
          file: {
            id: item.id || crypto.randomUUID(),
            name: item.fileName + '.stl',
            size: item.fileSizeBytes || 0,
            type: '.stl',
            url: item.fileUrl || '',
            uploadedAt: new Date(proj.savedAt),
            volumeMm3: vol,
            surfaceAreaMm2: item.surfaceAreaMm2 || 0,
            boundingBox: bb as [number, number, number],
            triangleCount: tri,
            isManifold: item.isManifold ?? true,
            geometryHash: '',
            analysisStatus: (hasUsableGeometry ? 'ready' : 'needs_recalculation') as AnalyzedFile['analysisStatus'],
            slicer: item.slicer,
            dfm: item.dfm,
          },
          config: {
            materialId: mat?.id || '1',
            color: item.color || 'White',
            infillPercent: item.infillPercent ?? 20,
            infillOptionId: item.infillOptionId || null,
            precisionId: item.precisionId || '2',
            precisionOptionId: item.precisionOptionId || null,
            quantity: item.quantity || 1,
            applicationCategoryId: item.applicationCategory || null,
            subApplicationId: item.subApplication || null,
            selectedProcessKey: item.processName || null,
            fileUrl: item.fileUrl,
          },
          viewer: {
            units: 'mm' as const,
            lastOrientation: 'FRONT' as const,
            isWireframe: false,
          },
          revision: 1,
          existsInLibrary: true,
          addedAt: new Date(proj.savedAt),
          pricing: item.unitPrice && item.totalPrice ? {
            unitPrice: item.unitPrice,
            totalPrice: item.totalPrice,
            breakdown: { materialCost: 0, printingCost: 0, finishingCost: 0 },
            estimatedDays: 2,
          } : undefined,
        };
      });

    const newItems = filesToAdd.map((file) => ({
      id: crypto.randomUUID(),
      file,
      config: {
        materialId: 'PLA',
        color: 'White',
        infillPercent: 20,
        infillOptionId: null as string | null,
        precisionId: '2',
        precisionOptionId: null as string | null,
        quantity: 1,
        applicationCategoryId: null,
        subApplicationId: null,
        selectedProcessKey: null,
      },
      viewer: {
        units: 'mm' as const,
        lastOrientation: 'FRONT' as const,
        isWireframe: false,
      },
      revision: 1,
      existsInLibrary: false,
      addedAt: new Date(),
    }));

    useCustomerJobStore.getState().setCurrentJob({
      id: selectedProjId,
      status: 'configuring',
      items: dedupeById([...reconstructedItems, ...newItems]),
      createdAt: new Date(proj.savedAt),
      updatedAt: new Date(),
    });

    toast({
      title: 'Added to project',
      description: `Successfully added ${filesToAdd.length} part${filesToAdd.length > 1 ? 's' : ''} to ${proj.name}.`,
    });

    navigate('/');
  };

  // ── Add files to new project ─────────────────────────────────
  const handleAddFilesToNewProject = (filesToAdd: AnalyzedFile[], projectName?: string) => {
    setActiveSessionProject(null);

    const newItems = filesToAdd.map((file) => ({
      id: crypto.randomUUID(),
      file,
      config: {
        materialId: 'PLA',
        color: 'White',
        infillPercent: 20,
        infillOptionId: null as string | null,
        precisionId: '2',
        precisionOptionId: null as string | null,
        quantity: 1,
        applicationCategoryId: null,
        subApplicationId: null,
        selectedProcessKey: null,
      },
      viewer: {
        units: 'mm' as const,
        lastOrientation: 'FRONT' as const,
        isWireframe: false,
      },
      revision: 1,
      existsInLibrary: false,
      addedAt: new Date(),
    }));

    useCustomerJobStore.getState().setCurrentJob({
      id: crypto.randomUUID(),
      name: projectName || undefined,
      status: 'configuring',
      items: newItems,
      createdAt: new Date(),
      updatedAt: new Date(),
    });

    toast({
      title: 'New project created',
      description: `Created a new project with ${filesToAdd.length} part${filesToAdd.length > 1 ? 's' : ''}.`,
    });

    navigate('/');
  };

  // ── File validation ──────────────────────────────────────────
  const validateFile = (file: File): { valid: boolean; error?: string } => {
    const ext = '.' + file.name.split('.').pop()?.toLowerCase();
    if (COMING_SOON_EXTENSIONS.includes(ext)) {
      return { valid: false, error: `${ext.toUpperCase()} support is coming soon! Currently only .STL files are supported.` };
    }
    if (!ACCEPTED_EXTENSIONS.includes(ext)) {
      return { valid: false, error: `Invalid file type. Supported format: .stl` };
    }
    // 300 MB with direct uploads on; #696's 30 MB limit and message otherwise.
    if (file.size > maxFileBytes) {
      return { valid: false, error: fileTooLargeMessage(uploadConfig) };
    }
    return { valid: true };
  };

  // ── Local geometry analysis ──────────────────────────────────
  const analyzeFile = async (fileWithStatus: FileWithStatus): Promise<AnalyzedFile | null> => {
    try {
      setFiles((prev) =>
        prev.map((f) => f.id === fileWithStatus.id ? { ...f, progress: 50 } : f)
      );

      // 1. Run local geometry analysis (fast — milliseconds)
      // A very large file is only checked by its header here: a full parse
      // would hold the whole file and its mesh in the browser.
      const result = fileWithStatus.file.size > LARGE_FILE_PREVIEW_BYTES
        ? await analyzeLargeStlFile(fileWithStatus.file)
        : await analyzeSTLFile(fileWithStatus.file);

      if (!result.ok) {
        const errorMsg = result.error?.message || 'Failed to parse STL geometry';
        setFiles((prev) =>
          prev.map((f) =>
            f.id === fileWithStatus.id
              ? {
                  ...f,
                  status: 'error',
                  error: errorMsg,
                  progress: 100,
                }
              : f
          )
        );
        return null;
      }

      geometryHashes.current.add(result.geometryHash);
      const localBlobUrl = URL.createObjectURL(fileWithStatus.file);
      const ext = fileWithStatus.file.name.split('.').pop()?.toLowerCase();

      const analyzed: AnalyzedFile = {
        id: fileWithStatus.id,
        name: fileWithStatus.file.name,
        size: fileWithStatus.file.size,
        type: '.' + ext,
        url: localBlobUrl,
        uploadedAt: new Date(),
        rawFile: fileWithStatus.file,
        geometryHash: result.geometryHash,
        volumeMm3: result.volumeMm3,
        surfaceAreaMm2: result.surfaceAreaMm2,
        boundingBox: result.boundingBox,
        triangleCount: result.triangleCount,
        isManifold: result.isManifold,
        analysisStatus: 'ready',
        dfm: undefined,
      };

      setFiles((prev) =>
        prev.map((f) =>
          f.id === fileWithStatus.id
            ? { ...f, status: 'ready', analyzed, progress: 100 }
            : f
        )
      );

      // No DFM call here: the score depends on the process and material the
      // customer picks, so it is computed once, server-side, by
      // /pricing/calculate after that selection.

      // 3. Save to local IndexedDB cache only — upload happens when the user
      //    clicks Confirm & Calculate in InlinePartCard (single-slice architecture,
      //    2026-09-10). Upload no longer fires on file drop to avoid the slicer-
      //    service duplication race and the unnecessary default-config slicer hit.
      LocalFileCache.saveFile(fileWithStatus.id, fileWithStatus.file).catch(console.warn);

      return analyzed;
    } catch (err) {
      console.error('File analysis failed:', err);
      setFiles((prev) =>
        prev.map((f) =>
          f.id === fileWithStatus.id
            ? { ...f, status: 'error', error: "We couldn't read this file" }
            : f
        )
      );
      return null;
    }
  };

  // ── Process files (After Rename & Project Selection) ───────────
  type RoutingDecision =
    | { type: 'auto' }
    | { type: 'existing', targetProjectId: string }
    | { type: 'new', newProjectName: string };

  const processFiles = async (fileList: FileList | File[], routing: RoutingDecision) => {
    const filesArray = Array.from(fileList);

    if (files.length + filesArray.length > MAX_FILES) {
      toast({ title: 'Upload Error', description: `Maximum ${MAX_FILES} files allowed`, variant: 'destructive' });
      return;
    }

    const newFiles: FileWithStatus[] = filesArray.map((file) => {
      const validation = validateFile(file);
      return {
        id: crypto.randomUUID(),
        file,
        status: validation.valid ? 'analyzing' : 'error',
        error: validation.error,
        progress: 0,
      };
    });

    const invalidFiles = newFiles.filter((f) => f.status === 'error');
    if (invalidFiles.length > 0) {
      toast({
        title: 'Validation Error',
        description: invalidFiles[0].error || 'One or more files failed validation.',
        variant: 'destructive'
      });
      if (invalidFiles.length === newFiles.length) {
        return;
      }
    }

    setFiles((prev) => [...prev, ...newFiles]);
    setIsProcessing(true);

    const validFiles = newFiles.filter((f) => f.status === 'analyzing');
    const analyzedFiles: AnalyzedFile[] = [];

    for (const fileWithStatus of validFiles) {
      const analyzed = await analyzeFile(fileWithStatus);
      if (analyzed) analyzedFiles.push(analyzed);
    }

    // Add all analyzed cards to the job immediately
    if (analyzedFiles.length > 0) {
      if (routing.type === 'existing') {
        if (currentJob && currentJob.id === routing.targetProjectId) {
          addFilesToJob(analyzedFiles);
        } else {
          handleAddFilesToExistingProject(analyzedFiles, routing.targetProjectId);
        }
      } else if (routing.type === 'new') {
        handleAddFilesToNewProject(analyzedFiles, routing.newProjectName);
      } else {
        addFilesToJob(analyzedFiles);
      }
    }

    setIsProcessing(false);
  };

  // ── Handle incoming files (Intercept for Rename) ──────────────
  const handleFiles = useCallback((fileList: FileList | File[]) => {
    // Over the upload limit: say so now, before asking for a name for a file
    // that can't be uploaded.
    // 300 MB with direct uploads on, MAX_UPLOAD_BYTES (30 MB) otherwise.
    const isOverLimit = (f: File) => f.size > maxFileBytes;
    const tooLarge = Array.from(fileList).filter(isOverLimit);
    if (tooLarge.length > 0) {
      toast({
        title: tooLarge.length === 1 ? `${tooLarge[0].name} can't be added` : `${tooLarge.length} files can't be added`,
        description: tooLarge.length === 1 ? fileTooLargeMessage(uploadConfig) : filesTooLargeMessage(uploadConfig),
        variant: 'destructive',
      });
    }
    const filesArray = Array.from(fileList).filter((f) => !isOverLimit(f));
    if (filesArray.length === 0) return;

    if (files.length + filesArray.length > MAX_FILES) {
      toast({ title: 'Upload Error', description: `Maximum ${MAX_FILES} files allowed`, variant: 'destructive' });
      return;
    }

    const initialRenameValues: Record<string, string> = {};
    filesArray.forEach((f) => {
      const nameWithoutExt = f.name.replace(/\.[^/.]+$/, "");
      initialRenameValues[f.name] = nameWithoutExt;
    });

    setRenameValues(initialRenameValues);
    setPendingRenameFiles(filesArray);
    setIsRenamePromptOpen(true);
  }, [files.length, maxFileBytes, uploadConfig]);

  const handleConfirmRename = () => {
    const renamedFiles = pendingRenameFiles.map((file) => {
      const ext = file.name.split('.').pop();
      const newName = renameValues[file.name]?.trim() || file.name.replace(/\.[^/.]+$/, "");
      const fullNewName = `${newName}.${ext}`;
      return new File([file], fullNewName, { type: file.type });
    });

    setIsRenamePromptOpen(false);
    
    if (projectOptions.length === 0) {
      setPendingRenameFiles([]);
      setRenameValues({});
      processFiles(renamedFiles, { type: 'auto' });
    } else if (activeProj && (activeProj.items?.length ?? 0) === 0) {
      // The open project is empty: the customer just made it (My Projects'
      // + button, #336), so the files go into it. Asking "existing or new
      // project?" right after they chose a new one was a second question.
      setPendingRenameFiles([]);
      setRenameValues({});
      processFiles(renamedFiles, { type: 'existing', targetProjectId: activeProj.id });
    } else {
      setPendingUnanalyzedFiles(renamedFiles);
      setIsUploadPromptOpen(true);
      setSelectedPromptOption('existing');
    }
  };

  const handleCancelRename = () => {
    setIsRenamePromptOpen(false);
    setPendingRenameFiles([]);
    setRenameValues({});
  };

  // ── Drag / input handlers ────────────────────────────────────
  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    handleFiles(e.dataTransfer.files);
  }, [handleFiles]);

  const handleDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(true);
  }, []);

  const handleDragLeave = useCallback(() => { setIsDragging(false); }, []);

  const handleFileInputChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) {
      handleFiles(e.target.files);
      e.target.value = ''; // Reset input so same file can be selected again
    }
  }, [handleFiles]);

  const handleRemoveFile = (fileId: string) => {
    setFiles((prev) => prev.filter((f) => f.id !== fileId));
    removeFileFromJob(fileId);
  };

  const handleRetryAnalysis = (fileId: string) => {
    const fileWithStatus = files.find(f => f.id === fileId);
    if (!fileWithStatus) return;
    setFiles(prev => prev.map(f => f.id === fileId ? { ...f, status: 'analyzing', error: undefined } : f));
    analyzeFile(fileWithStatus);
  };

  const handleToggleBulkSelect = (id: string, selected: boolean) => {
    setSelectedForBulk(prev => {
      const next = new Set(prev);
      if (selected) next.add(id);
      else next.delete(id);
      return next;
    });
  };

  const handleSelectAll = (selected: boolean) => {
    if (selected) setSelectedForBulk(new Set(jobItems.map(i => i.id)));
    else setSelectedForBulk(new Set());
  };

  const handleBulkApplyMaterial = (materialId: string) => {
    selectedForBulk.forEach(id => {
      handleConfigChange(id, { materialId });
    });
  };

  const handleBulkApplyInfill = (infillPercent: number) => {
    selectedForBulk.forEach(id => {
      handleConfigChange(id, { infillPercent });
    });
  };

  const handleBulkDelete = () => {
    selectedForBulk.forEach(id => {
      handleRemoveFile(id);
    });
    setSelectedForBulk(new Set());
  };

  const handleConfigChange = (itemId: string, config: any, options?: { skipRecalc?: boolean }) => {
    updateItemConfig(itemId, config);
    // Auto-recalc on config change removed (single-slice architecture, 2026-09-10).
    // Slicer-service is called ONLY when the user clicks Confirm & Calculate in the
    // InlinePartCard dialog. calculateItemPricing() was the source of Call 3 in the
    // duplicate-call audit (slicer_call_audit.md).
  };

  // ── Price calculated → auto-save project & upload file ──────
  const handlePriceCalculated = async (
    itemId: string,
    unitPrice: number,
    totalPrice: number,
    slicerData?: any,
    dfmData?: any,
    geometryData?: any,
    quoteLineId?: string,
    dfmVerdict?: string,
    dfmScore?: number,
    dfmReasons?: string[]
  ) => {
    const item = currentJob?.items.find((i) => i.id === itemId);
    if (!item) return;

    // 1. Save the real slicer price and analysis data into the store immediately
    useCustomerJobStore.setState((state) => {
      if (!state.currentJob) return {};
      return {
        currentJob: {
          ...state.currentJob,
          items: state.currentJob.items.map((i) =>
            i.id === itemId
              ? {
                ...i,
                file: {
                  ...i.file,
                  analysisStatus: 'ready' as const,
                  ...(slicerData ? { slicer: slicerData } : {}),
                  ...(dfmData ? { dfm: dfmData } : {}),
                  ...(geometryData ? {
                    volumeMm3: geometryData.volumeMm3,
                    surfaceAreaMm2: geometryData.surfaceAreaMm2,
                    boundingBox: geometryData.boundingBox,
                    triangleCount: geometryData.triangleCount,
                    isManifold: geometryData.isManifold,
                  } : {}),
                },
                previousTotalPrice: undefined,
                pricing: {
                  unitPrice,
                  totalPrice,
                  breakdown: { materialCost: 0, printingCost: 0, finishingCost: 0 },
                  estimatedDays: 2,
                  quoteLineId,
                  // Real, material-aware verdict/score from this same
                  // Calculate response — see MockPricing's doc and the
                  // failingDfmItems check below, which now prefers this
                  // over the stale upload-time score.
                  dfmVerdict,
                  dfmScore,
                  dfmReasons,
                } as any,
                // Priced after all: no longer waiting on engineers for this.
                config: { ...i.config, reviewReason: undefined } as any,
              }
              : i
          ),
        },
      };
    });

    // Update stable committed group for this item
    const updatedMockItem = {
      ...item,
      file: {
        ...item.file,
        analysisStatus: 'ready' as const,
        ...(slicerData ? { slicer: slicerData } : {}),
        ...(dfmData ? { dfm: dfmData } : {}),
      },
      pricing: {
        unitPrice,
        totalPrice,
        quoteLineId,
        dfmVerdict,
        dfmScore,
      },
    };
    const targetGroup = classifyJobItem(updatedMockItem);
    setCommittedGroupMap((prev) => ({ ...prev, [itemId]: targetGroup }));

    // Upload removed from here (single-slice architecture, 2026-09-10).
    // The file is uploaded by InlinePartCard.handleCalculate() inside the
    // Confirm & Calculate flow, before /pricing/calculate is called.
    // Keeping this second upload here would cause a duplicate PUT /files/upload
    // for every successful Calculate.

    // Pricing is managed in InlinePartCard local state (calcResult); no store update needed.
  };

  // ── Confirm Order (single part, entire project, or an explicit subset) ──
  // explicitItems (new, for the ready/help-split flow below) takes priority
  // over targetItemId when both could apply -- the split dialog knows
  // exactly which items are "ready" and passes them directly rather than
  // re-deriving a single id's worth of filtering.
  const handleConfirmOrder = async (
    targetItemId?: string,
    explicitItems?: typeof jobItems,
    options: { forReview?: boolean } = {},
  ) => {
    if (!currentJob || currentJob.items.length === 0 || isPlacingOrder || confirmingItemId) return;

    const itemsToConfirm = explicitItems
      ? explicitItems
      : targetItemId
        ? currentJob.items.filter((i) => i.id === targetItemId)
        : currentJob.items;

    if (itemsToConfirm.length === 0) return;

    // Check if any items are still calculating or unpriced. Also checks
    // quoteLineId specifically, not just totalPrice — confirm-order's
    // backend model requires quoteLineId as a real string per item; a
    // gap here (found live 2026-08-10) let an item with a defined
    // totalPrice but no quoteLineId slip past this guard, get pushed into
    // the order payload with quoteLineId: undefined, and 422 the WHOLE
    // order with no indication which part was the actual problem.
    const unpricedItems = itemsToConfirm.filter(
      (i) => !i.pricing || i.pricing.totalPrice === undefined || !i.pricing.quoteLineId
    );
    // For review, a part without an automatic price goes in with its reason.
    if (unpricedItems.length > 0 && !options.forReview) {
      toast({
        title: 'Cannot place order yet',
        description: targetItemId
          ? 'Please calculate the price for this part before confirming.'
          : `Please wait for all parts to finish pricing${unpricedItems.length <= 3 ? ` (${unpricedItems.map((i) => i.file.name).join(', ')})` : ''}.`,
        variant: 'destructive',
      });
      return;
    }

    // Mirror InlinePartCard's per-item DFM gate at the order level. Each
    // card's own "Confirm" button is disabled below this score, but this
    // "Get Quote for Entire Project" button is the only one actually wired
    // to a network call (each card's onPlaceOrder is a no-op) — without this
    // check here, a low-DFM part's per-card gate was purely decorative:
    // adding it to a job with other calculated parts and clicking this
    // button confirmed the order anyway, DFM score notwithstanding.
    //
    // Prefer the real, material-aware Calculate-time verdict
    // (i.pricing.dfmVerdict, threaded through from the same
    // /pricing/calculate response InlinePartCard's own Confirm button now
    // gates on — see handlePriceCalculated/calculateRealPricing) over the
    // stale upload-time score (i.file.dfm.printability_score, computed
    // once before any material was selected, never refreshed). Every item
    // reaching this point already has pricing.quoteLineId (checked above),
    // so a real dfmVerdict should be present; the legacy score is only a
    // fallback for the rare item priced through an older cached-pricing
    // path that never carried a verdict. This is the same underlying bug
    // as the stale-badge issue on InlinePartCard's own Confirm button,
    // fixed the same way — but it lives here because THIS is the check
    // that actually gates a real order.
    const failingDfmItems = itemsToConfirm.filter(
      (i) => i.pricing?.dfmVerdict === 'block' || i.pricing?.dfmVerdict === 'consult'
    );
    if (failingDfmItems.length > 0 && !options.forReview) {
      toast({
        title: 'Cannot place order yet',
        description: targetItemId
          ? 'This part scored below the printability threshold, so an engineer needs to review it first. Continue to send it for review.'
          : `${failingDfmItems.length} part${failingDfmItems.length > 1 ? 's' : ''} scored below the printability threshold. Continue to send ${failingDfmItems.length > 1 ? 'them' : 'it'} to an engineer for review, or remove ${failingDfmItems.length > 1 ? 'them' : 'it'}.`,
        variant: 'destructive',
      });
      return;
    }

    if (targetItemId) {
      setConfirmingItemId(targetItemId);
    } else {
      setIsPlacingOrder(true);
    }

    try {
      const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

      // Get logged-in user ID if available
      const { useCustomerAuthStore, isTokenExpired } = await import('@/store/authStore');
      // A session that ran out (or that the backend rejects, below) ends
      // here, keeping the project; logging back in returns to it.
      const askToLogInAgain = () => {
        useCustomerAuthStore.getState().expireSession();
        toast({
          title: 'Your session has expired',
          description: 'Log in again to place this order. Your project is saved and will be here when you return.',
          variant: 'destructive',
        });
        navigate('/login');
      };
      // Also when the session already ended in the background: the order
      // belongs on their account, not placed as a guest.
      const auth = useCustomerAuthStore.getState();
      if (isTokenExpired(auth.token) || (!auth.isAuthenticated && auth.expiredUserId)) {
        askToLogInAgain();
        return;
      }
      const userId = useCustomerAuthStore.getState().user?.id || undefined;

      const store = useCustomerJobStore.getState();

      // Ensure all blob uploads are finalized
      const itemsPayload = [];
      const reviewItemsPayload: Array<Record<string, unknown>> = [];

      for (const item of itemsToConfirm) {
        if (adoptStoredUrl(item, store.updateFileInJob)) {
          // Already uploaded by Calculate: nothing to upload (#317).
        } else if (item.file.url?.startsWith('blob:') && item.file.rawFile) {
          try {
            toast({ title: 'Finalizing uploads...', description: 'Please wait while we finish uploading your files.' });
            const res = await uploadFiles([item.file.rawFile]);
            const persistentUrl = res.files?.[0]?.url;
            if (persistentUrl) {
              if (item.file.url && item.file.url.startsWith('blob:')) {
                URL.revokeObjectURL(item.file.url);
              }
              store.updateFileInJob(item.file.id, { url: persistentUrl });
              store.updateItemConfig(item.file.id, { fileUrl: persistentUrl } as any);
              item.config.fileUrl = persistentUrl;
              item.file.url = persistentUrl;
            }
          } catch (e) {
            console.warn('Failed to finalize upload on Confirm:', e);
          }
        }

        const customerNote: string | undefined = (item.config as any)?.customerNote || undefined;
        if (item.pricing?.quoteLineId) {
          itemsPayload.push({
            quoteLineId: item.pricing.quoteLineId,
            quantity: item.config.quantity,
            ...(customerNote ? { customerNote } : {}),
          });
        } else if (options.forReview && item.file.url && !item.file.url.startsWith('blob:')) {
          // No automatic price (e.g. a mesh too complex to slice): our
          // engineers price it in the quote.
          reviewItemsPayload.push({
            fileUrl: item.file.url,
            fileName: item.file.name,
            quantity: item.config.quantity ?? 1,
            materialName: materials.find((m) => m.id === item.config.materialId)?.name,
            color: item.config.color,
            infillPercent: item.config.infillPercent,
            reason: [
              customerNote ? `Customer asked: ${customerNote}` : null,
              (item.config as any)?.reviewReason ? friendlyReviewReason((item.config as any).reviewReason) : null,
            ].filter(Boolean).join('; ') || undefined,
          });
        }
      }

      const activeProjId = useProjectStore.getState().activeSessionProjectId;
      const activeProj = useProjectStore.getState().projects.find((p) => p.id === activeProjId);
      // The name the customer sees (and staff see), not the stored "Project <n>".
      const projectName = activeProj
        ? projectDisplayName(activeProj.name, activeProj.items.map((i) => i.fileName), activeProj.createdAt || activeProj.savedAt)
        : undefined;
      const projectId = activeProj?.backendId || activeProjId || undefined;

      const payload = {
        userId,
        projectName,
        projectId,
        items: itemsPayload,
        reviewItems: reviewItemsPayload,
        createNewOrder: false,
      };

      const res = await fetch(`${BACKEND}/api/customers/confirm-order`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(payload),
      });

      if (res.status === 401) {
        askToLogInAgain();
        return;
      }

      if (!res.ok) {
        const body = await res.json().catch(() => null);
        const detail = typeof body?.detail === 'string' ? body.detail : body?.detail?.message;
        throw new Error(detail || `Server returned HTTP ${res.status}`);
      }

      const confirmedOrder = await res.json();

      // Do not prematurely mark the project as 'ordered'. The project remains
      // in its current state (e.g. 'configuring'/'quoted') until checkout
      // completion, where CheckoutPage.tsx calls markProjectOrdered.
      // Nothing is placed or paid yet -- the order is 'model_confirmed'
      // (pre-checkout). Copy must not read like a placed order.
      toast({
        title: targetItemId ? 'Model confirmed' : 'Project models confirmed',
        description: `Continue to checkout to place order ${confirmedOrder.orderNumber}. It stays under "Awaiting checkout" in My Orders until you do.`,
      });

      // Do NOT clear confirmed items from the configurator here.
      // If we remove them, the Project becomes empty ("No parts in this project")
      // before they even complete checkout. The project should retain its items
      // so they remain visible on the My Projects page. CheckoutPage will handle
      // cleaning up the active session when the order is fully placed.

      navigate(`/checkout?orderId=${confirmedOrder.orderId}`);
    } catch (err: any) {
      console.error('Failed to confirm order:', err);
      toast({
        title: "Couldn't confirm your parts",
        description: err?.message && !err.message.startsWith('Server returned')
          ? err.message
          : 'Please try again.',
        variant: 'destructive',
      });
    } finally {
      setIsPlacingOrder(false);
      setConfirmingItemId(null);
    }
  };

  // ── One Continue for the whole project (#343) ────────────────
  // Ticked ready parts -> one order (checkout); ticked flagged parts -> one
  // engineering request on this project. Nothing is ordered or paid for a
  // flagged part; the server enforces that too (confirm-order DFM gate).
  const isItemHelpRequested = (item: (typeof jobItems)[0]) =>
    Boolean((item.config as any)?.helpRequested) ||
    helpRequestedItemIds.has(item.id) ||
    helpRequestedItemIds.has(item.file.id) ||
    Boolean(activeProj?.items?.find((pi) => (pi.id === item.id || pi.fileId === item.file.id) && (pi as any).helpRequested));

  // Real state, not the displayed group: a part being edited stays shown in
  // its group, but once a change made its price stale it is not orderable.
  const reviewBeforePayment = useReviewBeforePayment();
  const unpricedCount = jobItems.filter((i) => classifyJobItem(i) === 'pricing').length;
  const selectedReady = readyItems.filter((i) => !excludedItemIds.has(i.id) && classifyJobItem(i) === 'ready');
  const selectedReview = reviewItems.filter((i) => !excludedItemIds.has(i.id) && !isItemHelpRequested(i) && classifyJobItem(i) === 'review');
  const selectedReadyTotal = selectedReady.reduce((sum, i) => sum + (i.pricing?.totalPrice ?? 0), 0);
  const isProjectBusy = isPlacingOrder || isSubmittingProject || confirmingItemId !== null;
  const canContinue = !isProjectBusy && unpricedCount === 0 && selectedReady.length + selectedReview.length > 0;
  const continueLabel = reviewBeforePayment
    ? 'Submit for review'
    : selectedReview.length === 0 ? 'Continue to checkout'
      : selectedReady.length === 0 ? 'Send to an engineer'
        : 'Continue';
  const plural = (n: number) => (n === 1 ? '' : 's');
  const formatInr = (v: number) => `₹${v.toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;

  const toggleItemSelected = (itemId: string, selected: boolean) => {
    setExcludedItemIds((prev) => {
      const next = new Set(prev);
      if (selected) next.delete(itemId);
      else next.add(itemId);
      return next;
    });
  };

  // Make sure a part's file is in storage before staff need it.
  const ensureStoredUpload = async (item: (typeof jobItems)[0]) => {
    const store = useCustomerJobStore.getState();
    if (adoptStoredUrl(item, store.updateFileInJob)) return;
    if (item.file.url?.startsWith('blob:') && item.file.rawFile) {
      const res = await uploadFiles([item.file.rawFile]);
      const persistentUrl = res.files?.[0]?.url;
      if (persistentUrl) {
        store.updateFileInJob(item.file.id, { url: persistentUrl });
        store.updateItemConfig(item.file.id, { fileUrl: persistentUrl } as any);
      }
    }
  };

  const handleContinue = async () => {
    setIsContinueDialogOpen(false);
    const ready = selectedReady;
    const review = selectedReview;

    if (reviewBeforePayment) {
      // One submission: our engineers review every ticked part (ready and
      // flagged) and send one quote; the customer pays after accepting it.
      await handleConfirmOrder(undefined, [...ready, ...review], { forReview: true });
      return;
    }

    if (review.length > 0) {
      setIsSubmittingProject(true);
      try {
        for (const item of review) {
          try {
            await ensureStoredUpload(item);
          } catch (e) {
            console.warn('Failed to finalize upload before engineering review:', e);
          }
        }
        const activeProjId = useProjectStore.getState().activeSessionProjectId;
        if (!activeProjId) throw new Error('We could not find your project. Please try again.');
        await useProjectStore.getState().syncToBackend(activeProjId);
        for (const item of review) {
          await useProjectStore.getState().requestItemHelp(activeProjId, item.id);
          setHelpRequestedItemIds((prev) => new Set(prev).add(item.id));
          updateItemConfig(item.id, { helpRequested: true } as any);
        }
        toast({
          title: `${review.length} part${plural(review.length)} sent for manual review`,
          description: 'Your quote will appear in My quotes, usually within 1 business day.',
        });
      } catch (err: any) {
        console.error('Failed to send parts for engineering review:', err);
        toast({
          title: 'Could not send parts for review',
          description: extractErrorMessage(err, 'Please try again.'),
          variant: 'destructive',
        });
        setIsSubmittingProject(false);
        return; // don't go to checkout with half the request unsent
      }
      setIsSubmittingProject(false);
    }

    if (ready.length > 0) {
      await handleConfirmOrder(undefined, ready);
    }
  };

  // ── Ask an engineer about a part (#379) ────
  // Not a separate lead any more: the part joins "Our engineers will review"
  // with the customer's question, goes in the same review submission, and
  // reaches staff on the order (OrderItem.reviewReason "Customer asked: ...").
  const handleGetHelp = async (itemId: string, description?: string) => {
    const item = useCustomerJobStore.getState().currentJob?.items.find((i) => i.id === itemId || i.file.id === itemId);
    if (!item) return;
    const note = description?.trim() || 'Please review this part';
    updateItemConfig(item.id, { askedEngineer: true, customerNote: note } as any);
    if (expandedItemId === item.id) setExpandedItemId(null);
    toast({
      title: 'Added to manual review',
      description: `${item.file.name.replace(/\.[^/.]+$/, '')} will be reviewed manually, with your question, when you submit this project.`,
    });
  };

  // ── Animation helpers ────────────────────────────────────────
  const colors = ['White', 'Black', 'Red', 'Blue', 'Green', 'Yellow', 'Orange'];

  useEffect(() => {
    const currentIds = jobItems.map((item) => item.id);
    const previousIds = new Set(previousItemIdsRef.current);
    const addedIds = currentIds.filter((id) => !previousIds.has(id));

    if (addedIds.length > 0) {
      setEnteringCardIds((prev) => {
        const next = new Set(prev);
        addedIds.forEach((id) => next.add(id));
        return next;
      });
      window.setTimeout(() => {
        setEnteringCardIds((prev) => {
          const next = new Set(prev);
          addedIds.forEach((id) => next.delete(id));
          return next;
        });
      }, 650);
    }

    previousItemIdsRef.current = currentIds;
  }, [jobItems]);

  // ── Load active project items into job store on mount ────────
  useEffect(() => {
    let isSubscribed = true;

    const loadProjectData = async () => {
      if (!activeSessionProjectId) return;

      const { projects, fetchProjectFromBackend } = useProjectStore.getState();

      // CRITICAL FIX: If we JUST auto-created the project and updated currentJob's ID to match, 
      // do NOT reload it from local storage! Reloading strips the physical file (rawFile) from memory.
      if (useCustomerJobStore.getState().currentJob?.id === activeSessionProjectId) {
        return;
      }

      // Wait until a real fetchConfigurations() round-trip has resolved
      // this session — NOT just materials.length > 0, which the
      // zustand `persist` middleware satisfies immediately on page load
      // from a possibly-stale localStorage snapshot. Reconstructing
      // against stale materials (e.g. right after a material was
      // renamed/re-priced in another session) can bake a wrong-but-
      // plausible materialId into this project's config permanently,
      // since this effect never re-runs once currentJob.id is set (see
      // the early-return above). Found live 2026-08-10: a resumed
      // project's background price-refresh 400'd against the live
      // backend using exactly this stale-data path. Confirmed by
      // replaying the DB's real persisted config for the flagged item
      // against the live backend directly — it succeeds cleanly, so the
      // mismatch was a client-side staleness race, not a backend issue.
      if (!configsLoaded) {
        return;
      }

      const localProj = projects.find((p) => p.id === activeSessionProjectId || p.backendId === activeSessionProjectId);

      // Helper to reconstruct items and update job store
      const applyProjectToJobStore = async (projData: any) => {
        if (!isSubscribed) return;

        const currentJob = useCustomerJobStore.getState().currentJob;
        const existingItems = currentJob?.id === activeSessionProjectId ? currentJob.items : [];

        const reconstructedItems = await Promise.all(projData.items.map(async (item: any) => {
          const existing = existingItems.find((i) => i.id === item.id || i.file.name.replace(/\.stl$/i, '') === item.fileName);
          if (existing) return existing;
          const mat = materials.find((m) => m.name === item.materialName);

          let rawFile: File | undefined = undefined;
          let fileUrl = item.fileUrl || '';

          // Try to get from local IndexedDB cache
          const targetFileId = item.fileId || item.id;
          const cachedFile = await LocalFileCache.getFile(targetFileId);
          if (cachedFile) {
            rawFile = cachedFile;
            fileUrl = URL.createObjectURL(cachedFile);
          }

          // Look up rich local metadata from the local project store to prevent backend updates from wiping it
          const localItem = localProj?.items?.find((i) => i.id === item.id || i.fileName === item.fileName);

          let volumeMm3 = item.volumeMm3 || localItem?.volumeMm3 || 0;
          let surfaceAreaMm2 = item.surfaceAreaMm2 || localItem?.surfaceAreaMm2 || 0;
          let boundingBox = item.boundingBox || localItem?.boundingBox || [0, 0, 0];
          let triangleCount = item.triangleCount || localItem?.triangleCount || 0;
          let isManifold = item.isManifold ?? localItem?.isManifold ?? true;
          const slicer = item.slicer || localItem?.slicer;
          const dfm = item.dfm || localItem?.dfm;

          // Fallback: If we have the raw file cached but volume/boundingBox are 0, re-analyze it locally
          const hasZeroGeometry = volumeMm3 <= 0 || triangleCount <= 0 || !boundingBox || (boundingBox[0] === 0 && boundingBox[1] === 0 && boundingBox[2] === 0);
          if (rawFile && hasZeroGeometry && rawFile.size <= LARGE_FILE_PREVIEW_BYTES) {
            try {
              const localAnalysis = await analyzeSTLFile(rawFile);
              if (localAnalysis.ok && localAnalysis.volumeMm3 > 0 && localAnalysis.triangleCount > 0) {
                volumeMm3 = localAnalysis.volumeMm3;
                surfaceAreaMm2 = localAnalysis.surfaceAreaMm2;
                boundingBox = localAnalysis.boundingBox;
                triangleCount = localAnalysis.triangleCount;
                isManifold = localAnalysis.isManifold;
              }
            } catch (err) {
              console.warn('Failed to re-analyze cached file:', err);
            }
          }
          
          const hasUsableGeometry = volumeMm3 > 0 && triangleCount > 0 && boundingBox && (boundingBox[0] > 0 || boundingBox[1] > 0 || boundingBox[2] > 0);

          return {
            id: item.id || crypto.randomUUID(),
            file: {
              id: item.fileId || item.id || crypto.randomUUID(),
              name: item.fileName + '.stl',
              // The stored size when the file isn't in memory: a reloaded
              // 300 MB part must not be previewed or downloaded.
              size: rawFile ? rawFile.size : (item.fileSizeBytes || localItem?.fileSizeBytes || 0),
              type: '.stl',
              url: fileUrl,
              rawFile: rawFile,
              uploadedAt: new Date(projData?.savedAt || new Date()),
              volumeMm3,
              surfaceAreaMm2,
              boundingBox,
              triangleCount,
              isManifold,
              geometryHash: '',
              analysisStatus: hasUsableGeometry ? 'ready' : 'needs_recalculation',
              slicer,
              dfm,
            },
            config: {
              // Was `mat?.id || (materials[0]?.id || '1')` — if this
              // project's saved materialName no longer matches any real
              // material, that silently substituted an ARBITRARY material
              // (whichever the admin materials array happened to return
              // first) instead of leaving the item honestly "needs a
              // material." Found live 2026-08-10 as the real root cause of
              // an intermittent, hard-to-pin-down pricing 400/mispricing
              // bug (same anti-pattern also existed in InlinePartCard.tsx's
              // wizard, fixed in the same pass — see its processMaterials
              // comment for the full mechanism). '1' is the genuine "not a
              // real material yet" sentinel the rest of this file already
              // uses (see addFilesToJob) — customerJobStore's
              // materialIsReal guard correctly skips pricing for it rather
              // than sending a doomed or wrong-material request.
              materialId: mat?.id || '1',
              color: item.color || 'White',
              infillPercent: item.infillPercent ?? 20,
              infillOptionId: null,
              precisionId: '2',
              precisionOptionId: null,
              quantity: item.quantity || 1,
              applicationCategoryId: item.applicationCategory || null,
              subApplicationId: item.subApplication || null,
              selectedProcessKey: item.processName || null,
              fileUrl: item.fileUrl,
              helpRequested: Boolean((item as any).helpRequested),
            },
            viewer: {
              units: 'mm' as const,
              lastOrientation: 'FRONT' as const,
              isWireframe: false,
            },
            revision: 1,
            existsInLibrary: true,
            addedAt: new Date(projData?.savedAt || new Date()),
            pricing: item.unitPrice && item.totalPrice ? {
              unitPrice: item.unitPrice,
              totalPrice: item.totalPrice,
              breakdown: { materialCost: 0, printingCost: 0, finishingCost: 0 },
              estimatedDays: 2,
              // Keep what makes the part orderable and correctly grouped after
              // a reload: without these it showed up "for review" (#343).
              quoteLineId: item.quoteLineId,
              dfmVerdict: item.quoteLineId ? item.dfmVerdict : undefined,
              dfmScore: item.dfmScore,
            } : undefined,
          };
        }));

        if (!isSubscribed) return;

        // Set the state in job store
        const dedupedItems = dedupeById(reconstructedItems);
        useCustomerJobStore.getState().setCurrentJob({
          id: activeSessionProjectId,
          status: projData.status || 'configuring',
          items: dedupedItems,
          createdAt: new Date(projData.savedAt || new Date()),
          updatedAt: new Date(),
        });

        // A reconstructed item's `pricing` above (line ~1033) is built
        // straight from ProjectItem's persisted unitPrice/totalPrice — but
        // ProjectItem has no quoteLineId column at all (it's a lightweight
        // autosave snapshot for session-resume/lead-routing, not a real
        // quote record), so this price can look complete on screen while
        // having nothing usable for checkout. Found live 2026-08-10: a
        // customer resuming a saved project saw a fully-priced, "Confirm"-
        // enabled part card that then failed at the project-level Confirm
        // step because there was no real quoteLineId behind it — correct
        // per the stricter guard added in that same fix, but a bad
        // experience requiring a manual "Recalculate" click to notice why.
        // Silently refresh any such item now, in the background, so a
        // real quoteLineId is already in place by the time the customer
        // tries to confirm — same calculation path a manual Recalculate
        // click would trigger, just proactive instead of reactive.
        // Session-restore auto-recalc removed (single-slice architecture, 2026-09-10).
        // Proactively re-pricing stale items on every page load was Call 4 in the
        // duplicate-call audit. Users must explicitly click Confirm & Calculate to refresh.
        // const staleItems = dedupedItems.filter((i) => i.pricing && !i.pricing.quoteLineId && i.file.slicer);
        // for (const item of staleItems) { calculateItemPricing(item.id); }
      };

      // If active project status is already 'ordered', do not load it into quote builder — clear active session so user sees a fresh page!
      if (localProj?.status === 'ordered') {
        setActiveSessionProject(null);
        useCustomerJobStore.getState().clearJob();
        setIsLoadingProject(false);
        return;
      }

      // 1. If we have the project locally in memory, load it instantly!
      if (localProj) {
        await applyProjectToJobStore(localProj);
      } else {
        // Show blocking loader only if we don't have local data
        setIsLoadingProject(true);
      }

      try {
        let activeProj = null;
        // 2. Fetch from backend in the background if synced
        if (!localProj || localProj.backendId) {
          const fetchId = localProj?.backendId || activeSessionProjectId;
          activeProj = await fetchProjectFromBackend(fetchId);
        }

        if (!isSubscribed) return;

        if (activeProj) {
          if (activeProj.status === 'ordered') {
            setActiveSessionProject(null);
            useCustomerJobStore.getState().clearJob();
            return;
          }
          await applyProjectToJobStore(activeProj);
        }
      } catch (err) {
        console.error('Error fetching project details from backend:', err);
      } finally {
        if (isSubscribed) {
          setIsLoadingProject(false);
        }
      }
    };

    loadProjectData();

    return () => {
      isSubscribed = false;
    };
  }, [activeSessionProjectId, materials, configsLoaded]);

  // ── Sync job items with projectStore automatically ───────────
  useEffect(() => {
    if (!currentJob) {
      // Job not loaded yet, don't auto-clear project status
      return;
    }

    const jobItems = currentJob.items;
    // Read actions directly from store (stable refs, not reactive) to avoid
    // including them in the dep array — doing so caused an infinite loop:
    // updateProject → Zustand setState → re-render → new fn reference → effect fires again.
    const { addProject: addProj, updateProject: updateProj, setActiveSessionProject: setActiveProj, activeSessionProjectId: sessionProjectId, projects } = useProjectStore.getState();
    
    if (sessionProjectId && currentJob.id !== sessionProjectId) {
      // Prevent cross-contamination during project switching race conditions
      return;
    }

    const projectExists = projects.some((p) => p.id === sessionProjectId);

    if (jobItems.length === 0) {
      if (sessionProjectId && projectExists) {
        updateProj(sessionProjectId, {
          items: [],
          totalPrice: 0,
        });
      }
      return;
    }

    let projectTotalPrice = 0;
    const projectItems = jobItems.map((i) => {
      const mat = materials.find((m) => m.id === i.config.materialId);
      const processKey = i.config.selectedProcessKey;
      const processLabel = processKey ? (PROCESS_LABELS[processKey as ProcessKey] ?? processKey) : undefined;

      if (i.pricing?.totalPrice) projectTotalPrice += i.pricing.totalPrice;

      return {
        id: i.id,
        fileId: i.file.id,
        fileName: i.file.name.replace(/\.[^/.]+$/, ''),
        materialName: mat?.name || 'Unknown Material',
        processName: i.config.selectedProcessKey || 'Unknown',
        color: i.config.color || 'White',
        infillPercent: i.config.infillPercent,
        infillOptionId: i.config.infillOptionId,
        precisionId: i.config.precisionId,
        precisionOptionId: i.config.precisionOptionId,
        quantity: i.config.quantity,
        applicationCategory: i.config.applicationCategoryId ?? undefined,
        subApplication: i.config.subApplicationId ?? undefined,
        unitPrice: i.pricing?.unitPrice,
        totalPrice: i.pricing?.totalPrice,
        fileUrl: i.config.fileUrl || (i.file.url?.startsWith('http') ? i.file.url : undefined),
        fileSizeBytes: i.file.size || undefined,
        volumeMm3: i.file.volumeMm3,
        surfaceAreaMm2: i.file.surfaceAreaMm2,
        boundingBox: i.file.boundingBox,
        isManifold: i.file.isManifold,
        triangleCount: i.file.triangleCount,
        slicer: i.file.slicer,
        dfm: i.file.dfm,
        dfmVerdict: i.pricing?.dfmVerdict,
        dfmScore: normalizeScore(i.pricing?.dfmScore ?? i.file.dfm?.printability_score),
        dfmReasons: extractDfmReasons(i),
        quoteLineId: i.pricing?.quoteLineId,
        helpRequested: Boolean((i.config as any)?.helpRequested) || helpRequestedItemIds.has(i.id) || helpRequestedItemIds.has(i.file.id),
      };
    });

    if (!sessionProjectId || !projectExists) {
      const newId = addProj({
        name: currentJob?.name,
        status: 'configuring',
        items: projectItems,
        totalPrice: projectTotalPrice,
      });
      useCustomerJobStore.setState((state) => ({
        currentJob: state.currentJob ? { ...state.currentJob, id: newId } : null
      }));
      setActiveProj(newId);
    } else {
      updateProj(sessionProjectId, {
        items: projectItems,
        totalPrice: projectTotalPrice,
      });
    }
  }, [currentJob, materials]);

  return (
    <div className="min-h-screen bg-transparent pb-16 transition-colors duration-300">

      {/* Header Card */}
      <div className="relative z-30 max-w-7xl mx-auto px-4 pt-4 mb-8">
        <div className="rounded-2xl bg-card border border-border p-6 transition-colors hover:border-primary">

          <div className="relative z-10">
            {activeSessionProjectId && projects.some((p) => p.id === activeSessionProjectId) ? (
              (() => {
                const activeProj = projects.find((p) => p.id === activeSessionProjectId)!;
                return (
                  <div>
                    <button
                      onClick={() => {
                        setActiveSessionProject(null);
                        useCustomerJobStore.getState().clearJob();
                      }}
                      className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors mb-2"
                    >
                      <ChevronLeft className="h-3 w-3" />
                      Back to Projects
                    </button>
                    <div className="flex items-center justify-between gap-4">
                      <div>
                        <div className="flex items-center gap-3">
                          <h1 className="text-2xl font-bold text-foreground tracking-tight">
                            {activeProj.name}
                          </h1>
                          {activeProj.status && (
                            <span className={cn(
                              "text-[9px] font-semibold px-2 py-0.5 rounded-full border shrink-0",
                              {
                                ordered: 'text-emerald-400 bg-emerald-500/10 border-emerald-500/20',
                                quoted: 'text-violet-400 bg-violet-500/10 border-violet-500/20',
                                in_review: 'text-blue-400 bg-blue-500/10 border-blue-500/20',
                                needs_help: 'text-amber-700 dark:text-amber-400 bg-amber-500/10 border-amber-500/20',
                              }[activeProj.status]
                            )}>
                              {
                                {
                                  ordered: 'Ordered',
                                  quoted: 'Quoted',
                                  in_review: 'In review',
                                  needs_help: 'Waiting for an engineer',
                                }[activeProj.status]
                              }
                            </span>
                          )}
                        </div>
                        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground mt-1">
                          <div className="flex items-center gap-1">
                            <Calendar className="h-3.5 w-3.5" />
                            {new Date(activeProj.savedAt).toLocaleDateString('en-IN', {
                              day: '2-digit',
                              month: 'short',
                              year: 'numeric',
                            })}
                          </div>
                          <div className="w-1.5 h-1.5 rounded-full bg-border" />
                          <div className="flex items-center gap-1">
                            <Package className="h-3.5 w-3.5" />
                            {activeProj.items?.length || 0} Parts
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })()
            ) : (
              <div className="flex items-center justify-between">
                <div>
                  <h1 className="text-2xl sm:text-3xl font-extrabold text-foreground tracking-tight bg-gradient-to-r from-foreground via-foreground to-primary/80 bg-clip-text">
                    Get a quote
                  </h1>
                  <p className="text-sm text-muted-foreground mt-1 font-sans flex items-center gap-2">
                    Upload your 3D files, choose your settings, and submit
                  </p>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="max-w-7xl mx-auto px-4 pb-6">
        {isLoadingProject ? (
          <div className="flex flex-col items-center justify-center py-32 gap-3 text-muted-foreground">
            <Loader2 className="h-10 w-10 text-primary animate-spin" />
            <p className="text-sm font-medium animate-pulse text-muted-foreground">Loading project details...</p>
          </div>
        ) : (
          <>
            {/* Ultra-Premium Glassmorphic Launchpad Drop Zone */}
            <div
              onDrop={handleDrop}
              onDragOver={handleDragOver}
              onDragLeave={handleDragLeave}
              className={cn(
                'group relative w-full rounded-2xl bg-card border border-border hover:border-primary p-4 sm:p-6 text-center transition-colors mb-5',
                isDragging && 'border-primary bg-primary/5'
              )}
            >
              {/* Laser Scan Line while uploaded 3D models are processed */}
              {isProcessing && <div className="scan-laser" />}

              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept={ACCEPTED_EXTENSIONS.join(',')}
                onChange={handleFileInputChange}
                className="hidden"
              />

              <div className="relative z-10 flex flex-col items-center">
                <div className="mb-3">
                  <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-secondary border border-border transition-colors group-hover:border-primary group-hover:bg-primary/10">
                    <Upload className="h-6 w-6 text-muted-foreground transition-colors group-hover:text-primary" />
                  </div>
                </div>

                <div className="mb-4">
                  <h2 className="text-base sm:text-lg font-bold text-foreground tracking-tight mb-1">
                    Drag and drop files, or click to upload
                  </h2>
                  <p className="text-[11px] sm:text-xs text-muted-foreground font-sans mb-0.5">
                    Supported file formats: <strong className="text-foreground">.stl</strong>
                  </p>
                  <p className="text-[11px] sm:text-xs text-muted-foreground/60 font-sans mb-1">
                    [Coming Soon : .step, .stp, .3mf, .obj, .iges, .igs]
                  </p>
                  <p className="text-[10px] sm:text-[11px] text-muted-foreground font-mono tracking-wider uppercase font-semibold">Maximum file size: {maxFileBytes / 1_000_000} MB</p>
                  {uploadConfig.directUploadEnabled && (
                    <p className="text-[11px] sm:text-xs text-muted-foreground font-sans mt-0.5" data-testid="auto-price-note">
                      {autoPriceNote(uploadConfig)}
                    </p>
                  )}
                </div>

                <button
                  onClick={() => fileInputRef.current?.click()}
                  className="inline-flex items-center gap-2 px-5 py-2 rounded-xl font-semibold text-sm transition-colors border border-primary bg-primary text-primary-foreground hover:bg-primary/90 active:scale-95"
                >
                  <Upload className="h-4 w-4" />
                  <span>Choose Files</span>
                  <ChevronRight className="h-4 w-4" />
                </button>
              </div>
            </div>

            {/* Parts Grid */}
            {jobItems.length > 0 && (
              <div>
                <div className="flex items-center justify-between mb-4 flex-wrap gap-4">
                  <div className="flex items-center gap-4 flex-wrap">
                    <label className="flex items-center gap-2 cursor-pointer bg-card px-3 py-1.5 rounded-lg border border-border shadow-sm hover:border-primary/50 transition-colors">
                      <input
                        type="checkbox"
                        checked={selectedForBulk.size === jobItems.length && jobItems.length > 0}
                        onChange={(e) => handleSelectAll(e.target.checked)}
                        className="w-4 h-4 rounded border-gray-400 bg-black/20 text-primary focus:ring-primary cursor-pointer"
                      />
                      <span className="text-sm font-medium text-muted-foreground">Select All</span>
                    </label>
                    <h2 className="text-lg font-semibold text-foreground tracking-wide">
                      Configure Your Parts ({jobItems.length})
                    </h2>

                    {selectedForBulk.size > 0 && (
                      <div className="flex items-center gap-3 bg-primary/10 px-4 py-2 rounded-xl border border-primary/20">
                        <span className="text-sm font-medium text-primary">{selectedForBulk.size} selected</span>

                        <div className="h-4 w-px bg-primary/20" />

                        <select
                          className="bg-transparent text-sm text-foreground outline-none border-b border-primary/30 pb-0.5 cursor-pointer sm:w-auto"
                          onChange={(e) => handleBulkApplyMaterial(e.target.value)}
                          value=""
                        >
                          <option className="bg-white dark:bg-slate-900 text-black dark:text-white" value="" disabled>Apply Material...</option>
                          {materials.map(m => (
                            <option className="bg-white dark:bg-slate-900 text-black dark:text-white" key={m.id} value={m.id}>{m.name}</option>
                          ))}
                        </select>

                        <select
                          className="bg-transparent text-sm text-foreground outline-none border-b border-primary/30 pb-0.5 cursor-pointer sm:w-auto"
                          onChange={(e) => handleBulkApplyInfill(Number(e.target.value))}
                          value=""
                        >
                          <option className="bg-white dark:bg-slate-900 text-black dark:text-white" value="" disabled>Apply Infill...</option>
                          {infillOptions.map(o => (
                            <option className="bg-white dark:bg-slate-900 text-black dark:text-white" key={o.id} value={o.percent}>{o.percent}%</option>
                          ))}
                        </select>

                        <div className="flex items-center gap-1 border-l border-primary/20 pl-2">
                          <button
                            onClick={handleBulkDelete}
                            className="p-1.5 hover:bg-destructive/10 text-muted-foreground hover:text-destructive rounded-md transition-colors"
                            title="Delete Selected"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                          <button
                            onClick={() => setSelectedForBulk(new Set())}
                            className="p-1.5 hover:bg-primary/20 text-muted-foreground hover:text-primary rounded-md transition-colors"
                            title="Clear Selection"
                          >
                            <X className="w-4 h-4" />
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                  {isProcessing && (
                    <div className="flex items-center gap-2 text-sm text-gray-400">
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Analyzing files...
                    </div>
                  )}
                </div>

                {(() => {
                  const renderPartCard = (item: (typeof jobItems)[0], showReviewReasons = false) => {
                    const isSelected = item.id === selectedItemId;
                    const reasons = showReviewReasons ? extractDfmReasons(item) : [];
                    return (
                      <div
                        key={item.id}
                        id={`part-card-${item.id}`}
                        className={cn(
                          'transition-all duration-500 rounded-xl flex flex-col',
                          enteringCardIds.has(item.id) && 'animate-part-card-enter',
                          isSelected && 'ring-2 ring-primary border-primary shadow-glow scale-[1.02]'
                        )}
                      >
                        <InlinePartCard
                          id={item.id}
                          name={item.file.name.replace(/\.[^/.]+$/, '')}
                          thumbnailUrl={item.file.url}
                          fileUrl={item.config.fileUrl}
                          onFileUploaded={(url) => useCustomerJobStore.getState().updateFileInJob(item.file.id, { url })}
                          rawFile={item.file.rawFile}
                          fileSizeBytes={item.file.size}
                          status={(!item.file.analysisStatus || item.file.analysisStatus === 'ready') ? 'ready' : item.file.analysisStatus === 'error' ? 'error' : item.file.analysisStatus === 'needs_recalculation' ? 'needs_recalculation' : 'analyzing'}
                          boundingBox={item.file.boundingBox}
                          volumeMm3={item.file.volumeMm3}
                          isManifold={item.file.isManifold}
                          slicer={item.file.slicer}
                          dfm={item.file.dfm}
                          materialId={item.config.materialId}
                          materialName={materials.find((m) => m.id === item.config.materialId)?.name ?? 'PLA'}
                          materials={materials}
                          color={item.config.color}
                          colors={colors}
                          infillPercent={item.config.infillPercent}
                          infillOptionId={item.config.infillOptionId ?? null}
                          infillOptions={infillOptions}
                          precisionId={item.config.precisionId}
                          precisionOptionId={item.config.precisionOptionId ?? null}
                          precisionOptions={precisionOptions}
                          quantity={item.config.quantity}
                          processes={processes}
                          applicationCategoryId={item.config.applicationCategoryId ?? null}
                          subApplicationId={item.config.subApplicationId ?? null}
                          selectedProcessKey={item.config.selectedProcessKey ?? null}
                          rotationXDeg={item.config.rotationXDeg}
                          rotationYDeg={item.config.rotationYDeg}
                          rotationZDeg={item.config.rotationZDeg}
                          unitPrice={item.pricing?.unitPrice}
                          totalPrice={item.pricing?.totalPrice}
                          previousTotalPrice={item.pricing ? undefined : item.previousTotalPrice}
                          isHelpRequested={
                            Boolean((item.config as any)?.helpRequested) ||
                            helpRequestedItemIds.has(item.id) ||
                            helpRequestedItemIds.has(item.file.id) ||
                            Boolean(activeProj?.items?.find((pi) => (pi.id === item.id || pi.fileId === item.file.id || pi.fileName === item.file.name.replace(/\.[^/.]+$/, '')) && (pi as any).helpRequested))
                          }
                          onRemove={() => handleRemoveFile(item.file.id)}
                          onConfigChange={(config, options) => handleConfigChange(item.id, config, options)}
                          onPriceCalculated={(u, t, s, d, g, q, dv, ds, dr) => { handlePriceCalculated(item.id, u, t, s, d, g, q, dv, ds, dr); }}
                          onPriceFailed={(reason, needsEngineer) => {
                            if (needsEngineer) {
                              updateItemConfig(item.id, { reviewReason: reason } as any);
                              if (expandedItemId === item.id) setExpandedItemId(null);
                            }
                          }}
                          onSlicerAnalyzed={(slicer) => updateFileInJob(item.id, { slicer })}
                          onPlaceOrder={() => {}}
                          hideOrderActions
                          isConfirmLoading={confirmingItemId === item.id || isPlacingOrder}
                          onGetHelp={(description) => handleGetHelp(item.id, description)}
                          show3D={active3DId === item.id}
                          onShow3DChange={(show) => setActive3DId(show ? item.id : null)}
                          onRetry={() => handleRetryAnalysis(item.id)}
                          isSelectedForBulk={selectedForBulk.has(item.id)}
                          onSelectForBulk={(selected) => handleToggleBulkSelect(item.id, selected)}
                          onFileIdChange={(newId, originalId, newUrl) => swapFileIdInJob(item.id, newId, originalId, newUrl)}
                        />
                        {showReviewReasons && reasons.length > 0 && (
                          <div className="mt-2 p-3 bg-amber-500/10 border border-amber-500/20 rounded-xl text-xs">
                            <div className="font-semibold flex items-center gap-1.5 text-amber-800 dark:text-amber-400 mb-1">
                              <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                              <span>Why this part needs engineering review:</span>
                            </div>
                            <ul className="list-disc list-inside space-y-0.5 text-amber-950 dark:text-amber-200/90 text-[11px]">
                              {reasons.map((r, idx) => (
                                <li key={idx}>{r}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </div>
                    );
                  };

                  const renderPartLine = (item: (typeof jobItems)[0], variant: 'ready' | 'review') => {
                    const materialName = materials.find((m) => m.id === item.config.materialId)?.name ?? 'PLA';
                    return (
                      <PartLine
                        key={item.id}
                        id={item.id}
                        name={item.file.name.replace(/\.[^/.]+$/, '')}
                        summary={`${materialName} · ${item.config.color || 'Default'} · ×${item.config.quantity ?? 1}`}
                        variant={variant}
                        dfmScore={normalizeScore(item.pricing?.dfmScore ?? item.file.dfm?.printability_score)}
                        totalPrice={item.pricing?.totalPrice}
                        reasons={variant === 'review' ? extractDfmReasons(item) : []}
                        selected={!excludedItemIds.has(item.id)}
                        helpRequested={variant === 'review' && isItemHelpRequested(item)}
                        onToggle={(selected) => toggleItemSelected(item.id, selected)}
                        onEdit={() => setExpandedItemId(item.id)}
                        onAskEngineer={variant === 'ready' ? () => setAskEngineerItemId(item.id) : undefined}
                      />
                    );
                  };

                  // A part being edited shows its full card in place; it keeps
                  // its group (committedGroupMap) until it's priced again.
                  const renderGroupItem = (item: (typeof jobItems)[0], variant: 'ready' | 'review') =>
                    expandedItemId === item.id ? (
                      <div key={item.id} className="grid grid-cols-1 gap-6 md:grid-cols-2 xl:grid-cols-3 py-2">
                        <div className="space-y-2">
                          <div className="flex justify-end">
                            <button
                              type="button"
                              onClick={() => setExpandedItemId(null)}
                              className="text-xs font-medium text-muted-foreground hover:text-foreground"
                            >
                              Done editing
                            </button>
                          </div>
                          {renderPartCard(item, variant === 'review')}
                        </div>
                      </div>
                    ) : (
                      renderPartLine(item, variant)
                    );

                  return (
                    <div className="pr-2 pb-6 space-y-8">
                      {/* Ready to Order Group */}
                      {readyItems.length > 0 && (
                        <div className="space-y-4">
                          <div className="flex items-center justify-between pb-2 border-b border-border/60">
                            <div className="flex items-center gap-2.5">
                              <div className="flex h-6 w-6 items-center justify-center rounded-full bg-emerald-500/10 text-emerald-700 dark:text-emerald-500 border border-emerald-500/20">
                                <Check className="w-3.5 h-3.5" />
                              </div>
                              <h3 className="font-semibold text-foreground text-base tracking-tight">
                                Ready to Order
                              </h3>
                              <span className="px-2 py-0.5 text-xs font-semibold rounded-full bg-emerald-500/10 text-emerald-700 dark:text-emerald-500 border border-emerald-500/20">
                                {readyItems.length}
                              </span>
                            </div>
                            <p className="text-xs text-muted-foreground hidden sm:block">
                              Passed manufacturing checks • Priced and ready
                            </p>
                          </div>
                          <div className="space-y-2">
                            {readyItems.map((item) => renderGroupItem(item, 'ready'))}
                          </div>
                        </div>
                      )}

                      {/* Needs Our Review Group */}
                      {reviewItems.length > 0 && (
                        <div className="space-y-4">
                          <div className="flex items-center justify-between pb-2 border-b border-border/60">
                            <div className="flex items-center gap-2.5">
                              <div className="flex h-6 w-6 items-center justify-center rounded-full bg-amber-500/10 text-amber-700 dark:text-amber-500 border border-amber-500/20">
                                <AlertTriangle className="w-3.5 h-3.5" />
                              </div>
                              <h3 className="font-semibold text-foreground text-base tracking-tight">
                                Needs manual review
                              </h3>
                              <span className="px-2 py-0.5 text-xs font-semibold rounded-full bg-amber-500/10 text-amber-700 dark:text-amber-500 border border-amber-500/20">
                                {reviewItems.length}
                              </span>
                            </div>
                            <p className="text-xs text-muted-foreground hidden sm:block">
                              These models are checked by hand before we quote them
                            </p>
                          </div>
                          <div className="space-y-2">
                            {reviewItems.map((item) => renderGroupItem(item, 'review'))}
                          </div>
                        </div>
                      )}

                      {/* Still Pricing / Calculating Group */}
                      {pricingItems.length > 0 && (
                        <div className="space-y-4">
                          <div className="flex items-center justify-between pb-2 border-b border-border/60">
                            <div className="flex items-center gap-2.5">
                              <div className="flex h-6 w-6 items-center justify-center rounded-full bg-blue-500/10 text-blue-500 border border-blue-500/20">
                                <SlidersHorizontal className="w-3.5 h-3.5" />
                              </div>
                              <h3 className="font-semibold text-foreground text-base tracking-tight">
                                Still configuring
                              </h3>
                              <span className="px-2 py-0.5 text-xs font-semibold rounded-full bg-blue-500/10 text-blue-500 border border-blue-500/20">
                                {pricingItems.length}
                              </span>
                            </div>
                            <p className="text-xs text-muted-foreground hidden sm:block">
                              Needs your input · finish the settings and calculate a price
                            </p>
                          </div>
                          <div className="grid grid-cols-1 gap-6 md:grid-cols-2 xl:grid-cols-3">
                            {pricingItems.map((item) => renderPartCard(item, false))}
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })()}

                {jobItems.length > 0 && (
                  <>
                    <div className="mt-8 border-t border-border pt-6 px-2 flex flex-col gap-3 sm:flex-row sm:items-center">
                      <div className="flex-1 text-sm text-muted-foreground" data-testid="continue-summary">
                        {unpricedCount > 0 ? (
                          `Finish configuring ${unpricedCount} part${plural(unpricedCount)} to continue.`
                        ) : selectedReady.length + selectedReview.length === 0 ? (
                          'Select at least one part.'
                        ) : (
                          <>
                            {selectedReady.length > 0 && (
                              <span className="font-medium text-foreground">
                                {selectedReady.length} ready · {formatInr(selectedReadyTotal)}
                              </span>
                            )}
                            {selectedReady.length > 0 && selectedReview.length > 0 && <span className="mx-2">·</span>}
                            {selectedReview.length > 0 && (
                              <span className="text-amber-700 dark:text-amber-500">{selectedReview.length} for engineering review</span>
                            )}
                          </>
                        )}
                      </div>
                      <button
                        id="btn-project-continue"
                        type="button"
                        onClick={() => setIsContinueDialogOpen(true)}
                        disabled={!canContinue}
                        className="group inline-flex items-center justify-center gap-2 rounded-lg bg-primary px-6 py-2.5 text-sm font-semibold text-primary-foreground shadow-sm transition-colors hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        {isProjectBusy && <Loader2 className="h-4 w-4 animate-spin" />}
                        <span>{isProjectBusy ? 'Processing...' : continueLabel}</span>
                        {!isProjectBusy && <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-1" />}
                      </button>
                    </div>

                    <AlertDialog open={isContinueDialogOpen} onOpenChange={setIsContinueDialogOpen}>
                      <AlertDialogContent>
                        <AlertDialogHeader>
                          <AlertDialogTitle>{continueLabel}</AlertDialogTitle>
                          <AlertDialogDescription asChild>
                            <div className="space-y-2 text-sm">
                              {reviewBeforePayment ? (
                                <>
                                  {/* Every order is reviewed before payment, but a part
                                      already priced keeps its price: "All 2 parts are
                                      checked by hand" read as if it would be re-priced. */}
                                  <ul className="space-y-1" data-testid="review-summary">
                                    {selectedReady.length > 0 && (
                                      <li>
                                        <span className="font-semibold text-foreground">
                                          {selectedReady.length} part{plural(selectedReady.length)} priced
                                        </span>{' '}
                                        ({formatInr(selectedReadyTotal)}){selectedReview.length > 0 ? '; that price stays.' : '.'}
                                      </li>
                                    )}
                                    {selectedReview.length > 0 && (
                                      <li>
                                        <span className="font-semibold text-foreground">
                                          {selectedReview.length} part{plural(selectedReview.length)} need{selectedReview.length === 1 ? 's' : ''} an engineer's price.
                                        </span>
                                      </li>
                                    )}
                                  </ul>
                                  <p>
                                    Our team checks the whole order and sends one quote to My quotes, usually within 1 business day.
                                  </p>
                                  <p>You pay only after you accept the quote. Next: your contact and delivery details.</p>
                                </>
                              ) : null}
                              {!reviewBeforePayment && selectedReady.length > 0 && (
                                <p>
                                  <span className="font-semibold text-foreground">
                                    {selectedReady.length} part{plural(selectedReady.length)} go{selectedReady.length === 1 ? 'es' : ''} to checkout
                                  </span>{' '}
                                  ({formatInr(selectedReadyTotal)}).
                                </p>
                              )}
                              {!reviewBeforePayment && selectedReview.length > 0 && (
                                <p>
                                  <span className="font-semibold text-foreground">
                                    {selectedReview.length} part{plural(selectedReview.length)} need{selectedReview.length === 1 ? 's' : ''} a manual review.
                                  </span>{' '}
                                  Your quote will appear in My quotes, usually within 1 business day.
                                </p>
                              )}
                            </div>
                          </AlertDialogDescription>
                        </AlertDialogHeader>
                        <AlertDialogFooter>
                          <AlertDialogCancel>Back</AlertDialogCancel>
                          <AlertDialogAction id="btn-project-continue-confirm" onClick={handleContinue}>
                            Confirm
                          </AlertDialogAction>
                        </AlertDialogFooter>
                      </AlertDialogContent>
                    </AlertDialog>
                  </>
                )}
              </div>
            )}

            {/* Simple Empty State */}
            {jobItems.length === 0 && !isProcessing && (
              <div className="py-6">
                <div className="group max-w-2xl mx-auto rounded-3xl bg-card border border-border p-8 sm:p-12 text-center shadow-sm hover:border-primary/60 transition-all duration-300">
                  <div className="flex flex-col items-center">
                    <div className="mb-4 flex h-16 w-16 items-center justify-center rounded-2xl bg-secondary border border-border transition-all duration-300 group-hover:scale-105 group-hover:border-primary/30 group-hover:bg-primary/5">
                      <FileText className="h-8 w-8 text-muted-foreground transition-colors duration-300 group-hover:text-primary" />
                    </div>

                    <h3 className="text-xl font-semibold text-foreground mb-2">
                      No Files Uploaded Yet
                    </h3>
                    <p className="text-sm text-muted-foreground max-w-sm">
                      Upload your STL files above to check printability and get a price.
                    </p>
                  </div>
                </div>
              </div>
            )}
          </>
        )}
      </div>
      {/* File Rename Dialog */}
      <Dialog open={isRenamePromptOpen} onOpenChange={(open) => {
        if (!open) handleCancelRename();
      }}>
        <DialogContent className="bg-card border-border text-foreground max-w-md rounded-2xl shadow-elevated">
          <DialogHeader className="space-y-2">
            <DialogTitle className="text-xl font-bold text-foreground tracking-tight">
              Name Your Files
            </DialogTitle>
            <DialogDescription className="text-muted-foreground text-sm">
              Please confirm or update the names for the files you are uploading.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-4 max-h-[60vh] overflow-y-auto px-1 pr-2 -mx-1">
            {pendingRenameFiles.map((file, idx) => {
              const ext = file.name.split('.').pop();
              return (
                <div key={idx} className="space-y-1.5 px-1">
                  <label className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                    File {idx + 1}
                  </label>
                  <div className="flex items-center gap-2">
                    <input
                      type="text"
                      value={renameValues[file.name] || ''}
                      onChange={(e) => setRenameValues(prev => ({ ...prev, [file.name]: e.target.value }))}
                      className="flex-1 px-3.5 py-2.5 bg-secondary/80 border border-border rounded-xl text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-primary focus:border-transparent font-medium"
                      placeholder="Enter file name"
                      autoFocus={idx === 0}
                    />
                    <span className="shrink-0 text-sm font-medium text-muted-foreground bg-secondary px-3 py-2.5 rounded-xl border border-border">
                      .{ext}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>

          <div className="flex items-center justify-end gap-3 pt-4 border-t border-border">
            <button
              type="button"
              onClick={handleCancelRename}
              className="px-4 py-2 text-sm text-muted-foreground hover:text-foreground transition-colors"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={handleConfirmRename}
              className="flex items-center gap-1.5 px-5 py-2.5 btn-3d rounded-xl font-semibold text-sm transition-all shadow-glow"
            >
              Continue
              <ArrowRight className="h-4 w-4" />
            </button>
          </div>
        </DialogContent>
      </Dialog>

      {/* "Ask an engineer about this part": the customer's question goes with
          the part into the review submission (#379). */}
      {(() => {
        const askItem = askEngineerItemId ? jobItems.find((i) => i.id === askEngineerItemId) : null;
        return (
          <GetHelpModal
            open={Boolean(askItem)}
            onOpenChange={(open) => { if (!open) setAskEngineerItemId(null); }}
            onSubmit={async (description) => {
              if (askItem) await handleGetHelp(askItem.id, description);
              setAskEngineerItemId(null);
            }}
            partDetails={askItem ? {
              id: askItem.id,
              fileName: askItem.file.name,
              materialName: materials.find((m) => m.id === askItem.config.materialId)?.name,
              color: askItem.config.color,
              infillPercent: askItem.config.infillPercent,
              quantity: askItem.config.quantity,
              totalPrice: askItem.pricing?.totalPrice,
            } : null}
          />
        );
      })()}

      {/* Upload project selection dialog */}
      <Dialog open={isUploadPromptOpen} onOpenChange={(open) => {
        setIsUploadPromptOpen(open);
        if (!open) setPendingUnanalyzedFiles([]);
      }}>
        <DialogContent className="bg-card border-border text-foreground max-w-lg rounded-2xl shadow-elevated">
          <DialogHeader className="space-y-3">
            <DialogTitle className="text-xl font-bold text-foreground tracking-tight">
              Do you want to add this part to an existing project or create a new project?
            </DialogTitle>
            <DialogDescription className="text-muted-foreground text-sm">
              You have previously created projects. Choose how you would like to organize your newly uploaded {pendingUnanalyzedFiles.length === 1 ? 'part' : 'parts'}.
            </DialogDescription>
          </DialogHeader>

          <div className="grid grid-cols-1 gap-4 py-4 sm:grid-cols-2">
            {/* Option 1: Existing Project */}
            <button
              type="button"
              disabled={projectOptions.length === 0}
              onClick={() => setSelectedPromptOption('existing')}
              className={cn(
                'flex flex-col text-left p-4 rounded-xl border transition-all duration-300 relative group overflow-hidden bg-secondary/60',
                projectOptions.length === 0 && 'opacity-50 cursor-not-allowed',
                selectedPromptOption === 'existing'
                  ? 'border-primary bg-primary/10 shadow-glow'
                  : 'border-border hover:border-primary/40 hover:bg-secondary'
              )}
            >
              <div className="flex items-center gap-3 mb-2">
                <div className={cn(
                  'w-8 h-8 rounded-lg flex items-center justify-center shrink-0 transition-colors',
                  selectedPromptOption === 'existing' ? 'bg-primary/20 text-primary' : 'bg-secondary text-muted-foreground'
                )}>
                  <FolderOpen className="h-4 w-4" />
                </div>
                <span className="font-semibold text-sm text-foreground">Existing Project</span>
              </div>
              <p className="text-xs text-muted-foreground leading-relaxed">
                Add the uploaded product to an existing project and see it alongside other parts.
              </p>
            </button>

            {/* Option 2: New Project */}
            <button
              type="button"
              onClick={() => setSelectedPromptOption('new')}
              className={cn(
                'flex flex-col text-left p-4 rounded-xl border transition-all duration-300 relative group overflow-hidden bg-secondary/60',
                selectedPromptOption === 'new'
                  ? 'border-primary bg-primary/10 shadow-glow'
                  : 'border-border hover:border-primary/40 hover:bg-secondary'
              )}
            >
              <div className="flex items-center gap-3 mb-2">
                <div className={cn(
                  'w-8 h-8 rounded-lg flex items-center justify-center shrink-0 transition-colors',
                  selectedPromptOption === 'new' ? 'bg-primary/20 text-primary' : 'bg-secondary text-muted-foreground'
                )}>
                  <FolderPlus className="h-4 w-4" />
                </div>
                <span className="font-semibold text-sm text-foreground">New Project</span>
              </div>
              <p className="text-xs text-muted-foreground leading-relaxed">
                Create a fresh new project and only associate the newly uploaded product with it.
              </p>
            </button>
          </div>

          {/* Conditional Dropdown for Existing Projects */}
          {selectedPromptOption === 'existing' && (
            <div className="space-y-2 py-2 animate-in fade-in slide-in-from-top-1 duration-200">
              <label className="block text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                Select Project
              </label>
              <select
                aria-label="Select Project"
                value={targetProjectId}
                onChange={(e) => setTargetProjectId(e.target.value)}
                className="w-full px-3.5 py-2.5 bg-secondary/80 border border-border rounded-xl text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-primary focus:border-transparent cursor-pointer font-medium"
              >
                {projectOptions.length === 0 ? (
                  <option value="" disabled>
                    No available projects
                  </option>
                ) : (
                  projectOptions.map((opt) => (
                    <option key={opt.id} value={opt.id}>
                      {opt.displayText}
                    </option>
                  ))
                )}
              </select>
            </div>
          )}

          {/* Conditional Input for New Project */}
          {selectedPromptOption === 'new' && (
            <div className="space-y-2 py-2 animate-in fade-in slide-in-from-top-1 duration-200">
              <label className="block text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                New Project Name
              </label>
              <input
                type="text"
                value={newProjectName}
                onChange={(e) => setNewProjectName(e.target.value)}
                placeholder="(Optional) e.g. Mechanical Parts V2"
                className="w-full px-3.5 py-2.5 bg-secondary/80 border border-border rounded-xl text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-primary focus:border-transparent font-medium"
              />
            </div>
          )}

          {/* Dialog Footer Actions */}
          <div className="flex items-center justify-end gap-3 mt-4 pt-4 border-t border-border">
            <button
              type="button"
              onClick={() => {
                setIsUploadPromptOpen(false);
                setPendingUnanalyzedFiles([]);
              }}
              className="px-4 py-2 text-sm text-muted-foreground hover:text-foreground transition-colors"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={() => {
                const routing = selectedPromptOption === 'existing'
                  ? { type: 'existing' as const, targetProjectId }
                  : { type: 'new' as const, newProjectName };

                processFiles(pendingUnanalyzedFiles, routing);

                setIsUploadPromptOpen(false);
                setPendingUnanalyzedFiles([]);
                setPendingRenameFiles([]);
                setRenameValues({});
                setNewProjectName('');
              }}
              className="flex items-center gap-1.5 px-5 py-2.5 btn-3d rounded-xl font-semibold text-sm transition-all shadow-glow"
            >
              Confirm
              <ArrowRight className="h-4 w-4" />
            </button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
