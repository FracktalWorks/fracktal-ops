import { useState, useCallback, useRef, useEffect, useMemo } from 'react';
import { toast } from '@/hooks/use-toast';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useAllReferenceData } from '@/hooks/useReferenceData';
import { useProjectStore } from '@/store/projectStore';
import { buildProjectDropdownOptions } from '@/lib/projectDropdownUtils';
import type { AnalyzedFile } from '@/types/customer';
import { InlinePartCard } from '@/components/parts/InlinePartCard';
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
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { analyzeSTLFile } from '@/lib/stlAnalyzer';
import { uploadFiles, analyzeDFM, getAuthHeaders } from '@/lib/api';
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
const MAX_FILE_SIZE = 50 * 1000 * 1000; // 50MB (decimal) — matches Supabase's real bucket cap; see upload.py's matching constant
// Matches InlinePartCard's own isDfmFail threshold (printability_score is
// 0.0-1.0, scaled to the same 0-100 int used there and by projects.py's
// DFM_LEAD_THRESHOLD) — kept in sync manually since there is no shared
// constant module yet. Lowered from 50 to 30 2026-08-04 per Pavan: no gate
// at all above 30, hard block below it, no surcharge tier.
const DFM_FAIL_THRESHOLD = 30;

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
  } = useCustomerJobStore();

  const jobItems = currentJob?.items || [];

  const {
    materials,
    processes,
    infillOptions,
    precisionOptions,
    isLoading: refDataLoading,
    isError: refDataError,
  } = useAllReferenceData();
  const configsLoaded = !refDataLoading && !refDataError;
  const {
    projects,
    addProject,
    updateProject,
    removeProject,
    markProjectOrdered,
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
  const [submittingHelpId, setSubmittingHelpId] = useState<string | null>(null);
  const [selectedForBulk, setSelectedForBulk] = useState<Set<string>>(new Set());
  const [currentPage, setCurrentPage] = useState(1);
  const [isPlacingOrder, setIsPlacingOrder] = useState(false);
  const [confirmingItemId, setConfirmingItemId] = useState<string | null>(null);
  const [helpRequestedItemIds, setHelpRequestedItemIds] = useState<Set<string>>(new Set());
  const [isSplitProjectDialogOpen, setIsSplitProjectDialogOpen] = useState(false);
  const [pendingHelpItems, setPendingHelpItems] = useState<typeof jobItems>([]);
  const [pendingReadyItems, setPendingReadyItems] = useState<typeof jobItems>([]);
  const ITEMS_PER_PAGE = 10;

  const fileInputRef = useRef<HTMLInputElement>(null);
  const geometryHashes = useRef<Set<string>>(new Set());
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
      return {
        id: item.id || crypto.randomUUID(),
        file: {
          id: item.id || crypto.randomUUID(),
          name: item.fileName + '.stl',
          size: 0,
          type: '.stl',
          url: item.fileUrl || '',
          uploadedAt: new Date(proj.savedAt),
          volumeMm3: item.volumeMm3 || 0,
          surfaceAreaMm2: item.surfaceAreaMm2 || 0,
          boundingBox: item.boundingBox || [0, 0, 0] as [number, number, number],
          triangleCount: item.triangleCount || 0,
          isManifold: item.isManifold ?? true,
          geometryHash: '',
          analysisStatus: 'ready' as const,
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
    if (file.size > MAX_FILE_SIZE) {
      return { valid: false, error: `File too large. Maximum size: ${MAX_FILE_SIZE / 1000 / 1000}MB` };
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
      const result = await analyzeSTLFile(fileWithStatus.file);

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

      // Run DFM in the background — the card is already visible with a real
      // model preview and geometry by this point (local analysis above is
      // synchronous/fast); DFM's network round-trip no longer blocks that.
      // Patches the already-added job item once it resolves, or leaves it
      // without a dfm badge on failure (matches the previous non-blocking
      // intent, just no longer serialized in front of card creation).
      if (ext === 'stl') {
        analyzeDFM(fileWithStatus.file)
          .then((dfmResult) => {
            useCustomerJobStore.getState().updateFileInJob(fileWithStatus.id, {
              dfm: dfmResult,
              isManifold: dfmResult.manifold.is_manifold,
            });
          })
          .catch((dfmErr) => {
            console.warn('DFM analysis failed (non-blocking):', dfmErr);
          });
      }

      // 3. Save to local IndexedDB cache and Upload to Supabase silently in the background
      LocalFileCache.saveFile(fileWithStatus.id, fileWithStatus.file).catch(console.warn);
      uploadFiles([fileWithStatus.file])
        .then((uploadRes) => {
          const persistentUrl = uploadRes.files?.[0]?.url;
          if (persistentUrl) {
            // Update both file.url and config.fileUrl to the persistent cloud URL
            const store = useCustomerJobStore.getState();
            store.updateFileInJob(fileWithStatus.id, { url: persistentUrl });
            // Also patch config.fileUrl so folderPath uses the real URL on confirm
            store.updateItemConfig(fileWithStatus.id, { fileUrl: persistentUrl } as any);
          }
        })
        .catch((uploadErr) => {
          console.warn('Background upload failed, blob URL will be used:', uploadErr);
        });

      return analyzed;
    } catch (err) {
      console.error('File analysis failed:', err);
      setFiles((prev) =>
        prev.map((f) =>
          f.id === fileWithStatus.id
            ? { ...f, status: 'error', error: 'Analysis failed' }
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
    const filesArray = Array.from(fileList);
    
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
  }, [files.length]);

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
    // skipRecalc: the caller (InlinePartCard's orientation apply/revert
    // flow) is about to trigger its own full, real recalculation directly
    // (handleCalculate) and report the result back via onPriceCalculated —
    // running this store-level recalc too would be a second, redundant
    // real /pricing/calculate request whose result gets overwritten a
    // moment later anyway. See InlinePartCardProps.onConfigChange's doc.
    if (!options?.skipRecalc) {
      calculateItemPricing(itemId);
    }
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
    dfmScore?: number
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
                  },
                }
              : i
          ),
        },
      };
    });

    // 2. Upload file to Supabase storage in background
    if (item.file.rawFile) {
      try {
        const res = await uploadFiles([item.file.rawFile]);
        const fileUrl = res?.files?.[0]?.url ?? (res as any)?.[0]?.url ?? undefined;
        if (fileUrl) {
          updateItemConfig(itemId, { fileUrl } as any);

          // Revoke the old blob URL to prevent memory leaks
          if (item.file.url && item.file.url.startsWith('blob:')) {
            URL.revokeObjectURL(item.file.url);
          }

          // Also update the main file URL so that subsequent renders immediately use the backend URL
          useCustomerJobStore.setState((state) => {
            if (!state.currentJob) return {};
            return {
              currentJob: {
                ...state.currentJob,
                items: state.currentJob.items.map((i) =>
                  i.id === itemId
                    ? { ...i, file: { ...i.file, url: fileUrl } }
                    : i
                ),
              },
            };
          });
        }
      } catch (err) {
        console.warn('Background upload failed:', err);
      }
    }

    // Pricing is managed in InlinePartCard local state (calcResult); no store update needed.
  };

  // ── Confirm Order (single part, entire project, or an explicit subset) ──
  // explicitItems (new, for the ready/help-split flow below) takes priority
  // over targetItemId when both could apply -- the split dialog knows
  // exactly which items are "ready" and passes them directly rather than
  // re-deriving a single id's worth of filtering.
  const handleConfirmOrder = async (targetItemId?: string, explicitItems?: typeof jobItems) => {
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
    if (unpricedItems.length > 0) {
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
    const failingDfmItems = itemsToConfirm.filter((i) => {
      if (i.pricing?.dfmVerdict !== undefined) {
        return i.pricing.dfmVerdict === 'block' || i.pricing.dfmVerdict === 'consult';
      }
      const score = i.file.dfm?.printability_score;
      return score != null && Math.round(score * 100) < DFM_FAIL_THRESHOLD;
    });
    if (failingDfmItems.length > 0) {
      toast({
        title: 'Cannot place order yet',
        description: targetItemId
          ? 'This part scored below the printability threshold. Use "Get Help" for manual review before confirming.'
          : `${failingDfmItems.length} part${failingDfmItems.length > 1 ? 's' : ''} scored below the printability threshold. Use "Get Help" on ${failingDfmItems.length > 1 ? 'those parts' : 'that part'} for manual review, or remove ${failingDfmItems.length > 1 ? 'them' : 'it'} before confirming.`,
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
      const { useCustomerAuthStore } = await import('@/store/authStore');
      const userId = useCustomerAuthStore.getState().user?.id || undefined;

      const store = useCustomerJobStore.getState();

      // Ensure all blob uploads are finalized
      const itemsPayload = [];

      for (const item of itemsToConfirm) {
        if (item.file.url?.startsWith('blob:') && item.file.rawFile) {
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

        itemsPayload.push({
          quoteLineId: item.pricing?.quoteLineId,
          quantity: item.config.quantity,
        });
      }

      const activeProjId = useProjectStore.getState().activeSessionProjectId;
      const activeProj = useProjectStore.getState().projects.find((p) => p.id === activeProjId);
      const projectName = activeProj?.name;
      const projectId = activeProj?.backendId || activeProjId || undefined;

      const payload = {
        userId,
        projectName,
        projectId,
        items: itemsPayload,
        createNewOrder: !!targetItemId,
      };

      const res = await fetch(`${BACKEND}/api/customers/confirm-order`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(payload),
      });

      if (res.status === 401) {
        toast({
          title: 'Please log in to continue',
          description: 'Your session has expired or you need to sign in to place this order.',
          variant: 'destructive',
        });
        navigate('/login');
        return;
      }

      if (!res.ok) {
        throw new Error(`Server returned HTTP ${res.status}`);
      }

      const confirmedOrder = await res.json();

      // Mark the ordered project status as 'ordered' immediately
      const targetProj = useProjectStore.getState().projects.find((p) =>
        (activeProjId && p.id === activeProjId) ||
        (currentJob?.id && p.id === currentJob.id) ||
        (projectName && p.name === projectName)
      );
      if (targetProj) {
        markProjectOrdered(targetProj.id);
      }

      toast({
        title: targetItemId ? 'Order Confirmed' : 'Project Order Confirmed',
        description: `Order ${confirmedOrder.orderNumber} has been confirmed. View it in "My Quotes".`,
      });

      // Clear confirmed items from the configurator
      for (const item of itemsToConfirm) {
        handleRemoveFile(item.file.id);
      }

      navigate(`/checkout?orderId=${confirmedOrder.orderId}`);
    } catch (err: any) {
      console.error('Failed to confirm order:', err);
      toast({
        title: 'Order Failed',
        description: 'There was an error confirming your order.',
        variant: 'destructive',
      });
    } finally {
      setIsPlacingOrder(false);
      setConfirmingItemId(null);
    }
  };

  // "Get Quote for Entire Project" -- before confirming everything at once,
  // checks whether any part is held back (already flagged via Get Help, or
  // failing DFM outright) and routes those separately from the "ready"
  // ones instead of silently including them in one order or silently
  // refusing the whole batch. Merged from #173/#174 on top of the
  // already-tested handleConfirmOrder (below) rather than a separate
  // duplicate order-submission function -- both now go through the same,
  // single confirm path (createNewOrder handling, DFM re-check, upload
  // finalization, etc.), just with a pre-filtered item list when split.
  const handlePlaceProjectOrder = async () => {
    if (!currentJob || currentJob.items.length === 0) return;

    const helpItems = currentJob.items.filter((i) => {
      const score = i.file.dfm?.printability_score;
      const isDfmBlocked = score != null && Math.round(score * 100) < DFM_FAIL_THRESHOLD;
      const isDfmVerdictBlocked = i.pricing?.dfmVerdict === 'block' || i.pricing?.dfmVerdict === 'consult';
      const isItemHelp =
        Boolean((i.config as any)?.helpRequested) ||
        helpRequestedItemIds.has(i.id) ||
        helpRequestedItemIds.has(i.file.id) ||
        Boolean(activeProj?.items?.find((pi) => (pi.id === i.id || pi.fileId === i.file.id || pi.fileName === i.file.name.replace(/\.[^/.]+$/, '')) && (pi as any).helpRequested));

      return isItemHelp || isDfmBlocked || isDfmVerdictBlocked;
    });

    const readyItems = currentJob.items.filter((i) => !helpItems.some((h) => h.id === i.id));

    if (helpItems.length > 0) {
      if (readyItems.length > 0) {
        setPendingHelpItems(helpItems);
        setPendingReadyItems(readyItems);
        setIsSplitProjectDialogOpen(true);
        return;
      } else {
        toast({
          title: 'Support Review Pending',
          description: 'All components in this project are awaiting internal team review. Please wait for internal response before placing an order.',
          variant: 'destructive',
        });
        return;
      }
    }

    await handleConfirmOrder();
  };

  const handlePlaceSingleOrder = (itemId: string) => handleConfirmOrder(itemId);

  const handleCreateNewProjectForReadyItems = async () => {
    if (pendingReadyItems.length === 0) return;
    setIsSplitProjectDialogOpen(false);

    const { useCustomerAuthStore } = await import('@/store/authStore');
    const authedUser = useCustomerAuthStore.getState().user;

    let projectTotalPrice = 0;
    const projectItems = pendingReadyItems.map((i) => {
      const mat = materials.find((m) => m.id === i.config.materialId);
      if (i.pricing?.totalPrice) projectTotalPrice += i.pricing.totalPrice;

      return {
        id: i.id,
        fileName: i.file.name.replace(/\.[^/.]+$/, ''),
        materialName: mat?.name ?? 'PLA',
        processName: 'FDM',
        applicationCategory: i.config.applicationCategoryId ?? undefined,
        subApplication: i.config.subApplicationId ?? undefined,
        color: i.config.color,
        infillPercent: i.config.infillPercent,
        quantity: i.config.quantity,
        unitPrice: i.pricing?.unitPrice,
        totalPrice: i.pricing?.totalPrice,
        fileUrl: i.config.fileUrl || (i.file.url?.startsWith('http') ? i.file.url : undefined),
        dfm: i.file.dfm,
      };
    });

    const newProjId = addProject({
      name: `Project ${pendingReadyItems[0]?.file.name.replace(/\.[^/.]+$/, '')} (Ready)`,
      status: 'configuring',
      items: projectItems,
      totalPrice: projectTotalPrice,
      customerEmail: authedUser?.email || undefined,
    });

    setActiveSessionProject(newProjId);

    // Keep only readyItems in active job session for checkout
    useCustomerJobStore.setState((state) => ({
      currentJob: state.currentJob
        ? { ...state.currentJob, items: pendingReadyItems }
        : null,
    }));

    toast({
      title: 'New Project Created for Ready Components',
      description: `Created a new project for ${pendingReadyItems.length} ready component${pendingReadyItems.length > 1 ? 's' : ''}. Proceeding to checkout.`,
    });

    // explicitItems (not a targetItemId) -- goes through the same confirm
    // path as everything else, scoped to just the ready subset, with the
    // real createNewOrder/DFM/upload-finalization logic intact.
    await handleConfirmOrder(undefined, pendingReadyItems);
  };

  // ── Get Help → sync project to backend ────
  const handleGetHelp = async (itemId: string, description?: string) => {
    setSubmittingHelpId(itemId);
    setHelpRequestedItemIds((prev) => new Set(prev).add(itemId));
    updateItemConfig(itemId, { helpRequested: true } as any);
    try {
      const { useCustomerAuthStore } = await import('@/store/authStore');
      const authedUser = useCustomerAuthStore.getState().user;

      let projectId = useProjectStore.getState().activeSessionProjectId;
      const projectExists = useProjectStore.getState().projects.some((p) => p.id === projectId);

      if (!projectId || !projectExists) {
        // Ensure pending background uploads are finished before saving!
        const store = useCustomerJobStore.getState();
        const pendingUploads = (currentJob?.items || []).filter((i) => i.file.url?.startsWith('blob:'));
        if (pendingUploads.length > 0) {
          for (const i of pendingUploads) {
            if (i.file.rawFile) {
              try {
                const res = await uploadFiles([i.file.rawFile]);
                const persistentUrl = res.files?.[0]?.url;
                if (persistentUrl) {
                  store.updateFileInJob(i.file.id, { url: persistentUrl });
                  store.updateItemConfig(i.file.id, { fileUrl: persistentUrl } as any);
                }
              } catch (e) {
                console.warn('Failed to finalize upload on Get Help:', e);
              }
            }
          }
        }

        // Re-fetch jobItems to get the updated URLs
        const updatedJobItems = useCustomerJobStore.getState().currentJob?.items || [];
        let projectTotalPrice = 0;
        const projectItems = updatedJobItems.map((i) => {
          const mat = materials.find((m) => m.id === i.config.materialId);
          const processKey = i.config.selectedProcessKey;
          const processLabel = processKey ? (PROCESS_LABELS[processKey as ProcessKey] ?? processKey) : undefined;

          if (i.pricing?.totalPrice) projectTotalPrice += i.pricing.totalPrice;

          return {
            id: i.id,
            fileName: i.file.name.replace(/\.[^/.]+$/, ''),
            materialName: mat?.name ?? 'PLA',
            processName: 'FDM',
            applicationCategory: i.config.applicationCategoryId ?? undefined,
            subApplication: i.config.subApplicationId ?? undefined,
            color: i.config.color,
            infillPercent: i.config.infillPercent,
            quantity: i.config.quantity,
            unitPrice: i.pricing?.unitPrice,
            totalPrice: i.pricing?.totalPrice,
            fileUrl: i.config.fileUrl || (i.file.url?.startsWith('http') ? i.file.url : undefined),
            dfm: i.file.dfm,
            helpRequested: Boolean((i.config as any)?.helpRequested) || i.id === itemId || i.file.id === itemId,
          };
        });

        projectId = addProject({
          status: 'needs_help',
          items: projectItems,
          totalPrice: projectTotalPrice,
          customerEmail: authedUser?.email || undefined,
          notes: description || undefined,
        });
        setActiveSessionProject(projectId);
      } else {
        const proj = projects.find((p) => p.id === projectId);
        const updatedItems = (proj?.items || []).map((pi) => {
          if (
            pi.id === itemId ||
            pi.fileId === itemId ||
            pi.fileName === currentJob?.items.find((i) => i.id === itemId || i.file.id === itemId)?.file.name.replace(/\.[^/.]+$/, '')
          ) {
            return { ...pi, helpRequested: true };
          }
          return pi;
        });
        updateProject(projectId, {
          status: 'needs_help',
          items: updatedItems,
          ...(!proj?.customerEmail && authedUser?.email ? { customerEmail: authedUser.email } : {}),
          ...(description ? { notes: description } : {}),
        });
        if (proj?.backendId) {
          await patchBackend(projectId, {
            status: 'needs_help',
            items: updatedItems,
            ...(description ? { notes: description } : {}),
          });
        } else {
          await syncToBackend(projectId);
        }
      }

      toast({
        title: 'Help Request Submitted',
        description: 'Your request has been submitted to the internal support team. We will get back to you shortly.',
      });
    } catch (err) {
      console.error('Failed to submit help request:', err);
      toast({
        title: 'Submission Failed',
        description: 'Failed to submit help request. Please try again.',
        variant: 'destructive',
      });
    } finally {
      setSubmittingHelpId(null);
    }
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
          if (rawFile && (volumeMm3 === 0 || boundingBox[0] === 0)) {
            try {
              const localAnalysis = await analyzeSTLFile(rawFile);
              volumeMm3 = localAnalysis.volumeMm3;
              surfaceAreaMm2 = localAnalysis.surfaceAreaMm2;
              boundingBox = localAnalysis.boundingBox;
              triangleCount = localAnalysis.triangleCount;
              isManifold = localAnalysis.isManifold;
            } catch (err) {
              console.warn('Failed to re-analyze cached file:', err);
            }
          }
          
          return {
            id: item.id || crypto.randomUUID(),
            file: {
              id: item.fileId || item.id || crypto.randomUUID(),
              name: item.fileName + '.stl',
              size: rawFile ? rawFile.size : 0,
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
              analysisStatus: 'ready' as const,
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
        const staleItems = dedupedItems.filter((i) => i.pricing && !i.pricing.quoteLineId && i.file.slicer);
        for (const item of staleItems) {
          calculateItemPricing(item.id);
        }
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
        volumeMm3: i.file.volumeMm3,
        surfaceAreaMm2: i.file.surfaceAreaMm2,
        boundingBox: i.file.boundingBox,
        isManifold: i.file.isManifold,
        triangleCount: i.file.triangleCount,
        slicer: i.file.slicer,
        dfm: i.file.dfm,
        helpRequested: Boolean((i.config as any)?.helpRequested),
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
    <div className="min-h-screen bg-transparent pb-32 transition-colors duration-300">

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
                                needs_help: 'text-amber-400 bg-amber-500/10 border-amber-500/20',
                              }[activeProj.status]
                            )}>
                              {
                                {
                                  ordered: 'Ordered',
                                  quoted: 'Quoted',
                                  in_review: 'In Review',
                                  needs_help: 'Needs Help',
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
                    Get Instant Quote
                  </h1>
                  <p className="text-sm text-muted-foreground mt-1 font-sans flex items-center gap-2">
                    Upload your 3D files, configure parameters, and order directly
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
              {/* Laser Scan Line when processing CAD files */}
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
                    Drag and drop files or Click to upload
                  </h2>
                  <p className="text-[11px] sm:text-xs text-muted-foreground font-sans mb-0.5">
                    Supported file formats: <strong className="text-foreground">.stl</strong>
                  </p>
                  <p className="text-[11px] sm:text-xs text-muted-foreground/60 font-sans mb-1">
                    [Coming Soon : .step, .stp, .3mf, .obj, .iges, .igs]
                  </p>
                  <p className="text-[10px] sm:text-[11px] text-muted-foreground font-mono tracking-wider uppercase font-semibold">Maximum file size: {MAX_FILE_SIZE / 1000 / 1000}MB</p>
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

            <div className="pr-2 pb-6">
              <div className="grid grid-cols-1 gap-6 md:grid-cols-2 xl:grid-cols-3">
                {jobItems.slice((currentPage - 1) * ITEMS_PER_PAGE, currentPage * ITEMS_PER_PAGE).map((item) => {
                  const isSelected = item.id === selectedItemId;
                  return (
                    <div
                      key={item.id}
                      id={`part-card-${item.id}`}
                      className={cn(
                        'transition-all duration-500 rounded-xl',
                        enteringCardIds.has(item.id) && 'animate-part-card-enter',
                        isSelected && 'ring-2 ring-primary border-primary shadow-glow scale-[1.02]'
                      )}
                    >
                      <InlinePartCard
                        id={item.id}
                        name={item.file.name.replace(/\.[^/.]+$/, '')}
                        thumbnailUrl={item.file.url}
                        fileUrl={item.config.fileUrl}
                        rawFile={item.file.rawFile}
                        status={(!item.file.analysisStatus || item.file.analysisStatus === 'ready') ? 'ready' : item.file.analysisStatus === 'error' ? 'error' : 'analyzing'}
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
                        infillOptions={infillOptions.map((o) => ({ id: o.id, name: o.name, percent: o.percent }))}
                        precisionId={item.config.precisionId}
                        precisionOptionId={item.config.precisionOptionId ?? null}
                        precisionOptions={precisionOptions.map((o) => ({ id: o.id, name: o.name, layerHeight: o.layerHeight }))}
                        quantity={item.config.quantity}
                        supportEnabled={item.config.supportEnabled !== false}
                        processes={processes}
                        applicationCategoryId={item.config.applicationCategoryId ?? null}
                        subApplicationId={item.config.subApplicationId ?? null}
                        selectedProcessKey={item.config.selectedProcessKey ?? null}
                        rotationXDeg={item.config.rotationXDeg}
                        rotationYDeg={item.config.rotationYDeg}
                        rotationZDeg={item.config.rotationZDeg}
                        unitPrice={item.pricing?.unitPrice}
                        totalPrice={item.pricing?.totalPrice}
                        isHelpRequested={
                          Boolean((item.config as any)?.helpRequested) ||
                          helpRequestedItemIds.has(item.id) ||
                          helpRequestedItemIds.has(item.file.id) ||
                          Boolean(activeProj?.items?.find((pi) => (pi.id === item.id || pi.fileId === item.file.id || pi.fileName === item.file.name.replace(/\.[^/.]+$/, '')) && (pi as any).helpRequested))
                        }
                        onRemove={() => handleRemoveFile(item.file.id)}
                        onConfigChange={(config, options) => handleConfigChange(item.id, config, options)}
                        onPriceCalculated={(u, t, s, d, g, q, dv, ds) => { handlePriceCalculated(item.id, u, t, s, d, g, q, dv, ds); }}
                        onSlicerAnalyzed={(slicer) => updateFileInJob(item.id, { slicer })}
                        onPlaceOrder={() => handlePlaceSingleOrder(item.id)}
                        isConfirmLoading={confirmingItemId === item.id || isPlacingOrder}
                        onGetHelp={(description) => handleGetHelp(item.id, description)}
                        isHelpLoading={submittingHelpId === item.id}
                        show3D={active3DId === item.id}
                        onShow3DChange={(show) => setActive3DId(show ? item.id : null)}
                        onRetry={() => handleRetryAnalysis(item.id)}
                        isSelectedForBulk={selectedForBulk.has(item.id)}
                        onSelectForBulk={(selected) => handleToggleBulkSelect(item.id, selected)}
                      />
                    </div>
                  );
                })}
              </div>
              {jobItems.length > ITEMS_PER_PAGE && (
                <div className="flex items-center justify-center gap-4 mt-8 pb-4">
                  <button
                    onClick={() => setCurrentPage(p => Math.max(1, p - 1))}
                    disabled={currentPage === 1}
                    className="p-2 rounded-lg border border-border bg-card disabled:opacity-50 hover:bg-secondary transition-colors"
                  >
                    <ChevronLeft className="w-5 h-5" />
                  </button>
                  <span className="text-sm font-medium text-foreground">
                    Page {currentPage} of {Math.ceil(jobItems.length / ITEMS_PER_PAGE)}
                  </span>
                  <button
                    onClick={() => setCurrentPage(p => Math.min(Math.ceil(jobItems.length / ITEMS_PER_PAGE), p + 1))}
                    disabled={currentPage === Math.ceil(jobItems.length / ITEMS_PER_PAGE)}
                    className="p-2 rounded-lg border border-border bg-card disabled:opacity-50 hover:bg-secondary transition-colors"
                  >
                    <ChevronRight className="w-5 h-5" />
                  </button>
                </div>
              )}
            </div>

            {jobItems.length > 0 && (
              <div className="mt-8 pt-6 border-t border-border flex justify-end px-2">
                <button
                  onClick={handlePlaceProjectOrder}
                  disabled={
                    isPlacingOrder ||
                    confirmingItemId !== null ||
                    jobItems.some(i => !i.pricing || i.pricing.totalPrice === undefined) ||
                    jobItems.some(i => {
                      const score = i.file.dfm?.printability_score;
                      return score != null && Math.round(score * 100) < DFM_FAIL_THRESHOLD;
                    })
                  }
                  className="group relative inline-flex items-center gap-2 px-6 py-3 rounded-lg font-semibold text-sm transition-colors duration-200 bg-primary hover:bg-primary/90 text-primary-foreground disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {isPlacingOrder ? <Loader2 className="h-4 w-4 animate-spin" /> : <Package className="h-4 w-4" />}
                  <span>{isPlacingOrder ? 'Processing...' : 'Get Quote for Entire Project'}</span>
                  {!isPlacingOrder && <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-1" />}
                </button>
              </div>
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
                      Upload your 3D CAD files above to begin instant AI manufacturing analysis and pricing.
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

      {/* Upload project selection dialog */}
      <Dialog open={isUploadPromptOpen} onOpenChange={(open) => {
        setIsUploadPromptOpen(open);
        if (!open) setPendingUnanalyzedFiles([]);
      }}>
        <DialogContent className="bg-card border-border text-foreground max-w-lg rounded-2xl shadow-elevated">
          <DialogHeader className="space-y-3">
            <DialogTitle className="text-xl font-bold text-foreground tracking-tight">
              Do you want to add this product to an existing project or create a new project?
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

      {/* Split Project Dialog for Mixed Help & Ready Components */}
      <Dialog open={isSplitProjectDialogOpen} onOpenChange={setIsSplitProjectDialogOpen}>
        <DialogContent className="bg-card border-border text-foreground max-w-lg rounded-2xl shadow-elevated p-6">
          <DialogHeader className="space-y-2">
            <DialogTitle className="text-xl font-bold text-foreground tracking-tight flex items-center gap-2">
              <AlertTriangle className="h-5 w-5 text-amber-400" />
              <span>Support Request Pending for Components</span>
            </DialogTitle>
            <DialogDescription className="text-muted-foreground text-xs leading-relaxed">
              Hey! You have requested help for component(s) in this project. You can wait for the internal team to respond, or create a new project for ready components so you can proceed immediately.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-3">
            {/* Help Items Box */}
            <div className="rounded-xl bg-amber-500/10 border border-amber-500/20 p-3.5 space-y-2">
              <span className="text-[10px] font-bold uppercase tracking-wider text-amber-400 flex items-center gap-1.5">
                <HelpCircle className="h-3.5 w-3.5" />
                Awaiting Internal Team Response ({pendingHelpItems.length})
              </span>
              <div className="space-y-1 max-h-32 overflow-y-auto pr-1">
                {pendingHelpItems.map((item) => (
                  <div key={item.id} className="flex items-center justify-between text-xs py-1 px-2.5 rounded-lg bg-card/60 border border-amber-500/10">
                    <span className="font-semibold text-foreground truncate">{item.file.name}</span>
                    <span className="text-[10px] font-medium text-amber-400 shrink-0">Help Requested</span>
                  </div>
                ))}
              </div>
            </div>

            {/* Ready Items Box */}
            <div className="rounded-xl bg-emerald-500/10 border border-emerald-500/20 p-3.5 space-y-2">
              <span className="text-[10px] font-bold uppercase tracking-wider text-emerald-400 flex items-center gap-1.5">
                <Check className="h-3.5 w-3.5" />
                Ready to Quote & Order ({pendingReadyItems.length})
              </span>
              <div className="space-y-1 max-h-32 overflow-y-auto pr-1">
                {pendingReadyItems.map((item) => (
                  <div key={item.id} className="flex items-center justify-between text-xs py-1 px-2.5 rounded-lg bg-card/60 border border-emerald-500/10">
                    <span className="font-semibold text-foreground truncate">{item.file.name}</span>
                    <span className="font-mono text-emerald-400 font-bold shrink-0">
                      ₹{item.pricing?.totalPrice?.toLocaleString('en-IN') ?? '0'}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="flex flex-col sm:flex-row items-center justify-end gap-3 pt-3 border-t border-border">
            <button
              type="button"
              onClick={() => setIsSplitProjectDialogOpen(false)}
              className="w-full sm:w-auto px-4 py-2.5 rounded-xl border border-border bg-secondary hover:bg-secondary/80 text-muted-foreground hover:text-foreground text-xs font-semibold transition-colors text-center"
            >
              Wait for Internal Response
            </button>
            <button
              type="button"
              onClick={handleCreateNewProjectForReadyItems}
              className="w-full sm:w-auto flex items-center justify-center gap-2 px-5 py-2.5 bg-primary hover:bg-primary/90 text-primary-foreground rounded-xl font-semibold text-xs transition-all shadow-glow font-medium"
            >
              <FolderPlus className="h-4 w-4" />
              <span>Create New Project for Ready Components</span>
            </button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
