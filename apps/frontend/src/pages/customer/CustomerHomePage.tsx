import { useState, useCallback, useRef, useEffect } from 'react';
<<<<<<< HEAD
import { toast } from '@/hooks/use-toast';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useAdminStore } from '@/store/adminStore';
import { useUIStore } from '@/store/uiStore';
import { useProjectStore } from '@/store/projectStore';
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
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { analyzeSTLFile } from '@/lib/stlAnalyzer';
import { uploadFiles, analyzeDFM } from '@/lib/api';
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

const ACCEPTED_EXTENSIONS = ['.stl', '.step', '.stp', '.3mf', '.obj', '.iges', '.igs'];
const MAX_FILES = 50;
const MAX_FILE_SIZE = 100 * 1024 * 1024; // 100MB
=======
import { useNavigate } from 'react-router-dom';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useAdminStore } from '@/store/adminStore';
import { useUIStore } from '@/store/uiStore';
import type { AnalyzedFile } from '@/types/customer';
import { InlinePartCard } from '@/components/parts/InlinePartCard';
import { StickyCartSummary } from '@/components/parts/StickyCartSummary';
import {
  Upload,
  FileText,
  X,
  CheckCircle,
  AlertCircle,
  Loader2,
  Info,
} from 'lucide-react';
import { cn } from '@/lib/utils';

const ACCEPTED_EXTENSIONS = ['.stl', '.step', '.stp', '.3mf', '.obj', '.iges', '.igs'];
const MAX_FILES = 50;
const MAX_FILE_SIZE = 40 * 1024 * 1024; // 40MB
>>>>>>> 0e844a61 (first commit)

interface FileWithStatus {
  id: string;
  file: File;
  status: 'pending' | 'analyzing' | 'ready' | 'error' | 'duplicate';
  error?: string;
  analyzed?: AnalyzedFile;
  progress: number;
}

<<<<<<< HEAD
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

  const { materials, processes, infillOptions, precisionOptions, fetchConfigurations } = useAdminStore();
  const { addNotification } = useUIStore();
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

  const activeProj = activeSessionProjectId ? projects.find((p) => p.id === activeSessionProjectId) : null;
  const projectStatus = activeProj?.status;

  // Fetch infill and precision options from DB on mount
  useEffect(() => {
    fetchConfigurations();
  }, []);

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
  const ITEMS_PER_PAGE = 10;

  const fileInputRef = useRef<HTMLInputElement>(null);
  const geometryHashes = useRef<Set<string>>(new Set());
  const previousItemIdsRef = useRef<string[]>([]);

  // ── Set default target project ID when prompt opens ──────────
  useEffect(() => {
    if (isUploadPromptOpen) {
      if (currentJob) {
        setTargetProjectId(currentJob.id);
      } else if (activeSessionProjectId) {
        setTargetProjectId(activeSessionProjectId);
      } else if (projects.length > 0) {
        setTargetProjectId(projects[0].id);
      }
    }
  }, [isUploadPromptOpen, activeSessionProjectId, projects, currentJob]);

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
          volumeMm3: 0,
          surfaceAreaMm2: 0,
          boundingBox: [0, 0, 0] as [number, number, number],
          triangleCount: 0,
          isManifold: true,
          geometryHash: '',
          analysisStatus: 'ready' as const,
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
        materialId: '1',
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

    useCustomerJobStore.setState({
      currentJob: {
        id: selectedProjId,
        status: 'configuring',
        items: dedupeById([...reconstructedItems, ...newItems]),
        createdAt: new Date(proj.savedAt),
        updatedAt: new Date(),
      },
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
        materialId: '1',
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

    useCustomerJobStore.setState({
      currentJob: {
        id: crypto.randomUUID(),
        name: projectName || undefined,
        status: 'configuring',
        items: newItems,
        createdAt: new Date(),
        updatedAt: new Date(),
      },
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
    if (!ACCEPTED_EXTENSIONS.includes(ext)) {
      return { valid: false, error: `Invalid file type. Accepted: ${ACCEPTED_EXTENSIONS.join(', ')}` };
    }
    if (file.size > MAX_FILE_SIZE) {
      return { valid: false, error: `File too large. Maximum size: ${MAX_FILE_SIZE / 1024 / 1024}MB` };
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
=======
export default function CustomerHomePage() {
  const navigate = useNavigate();
  const { 
    currentJob, 
    addFilesToJob, 
    updateItemConfig, 
    calculateItemPricing,
    addToCart,
    cart,
    removeFromCart,
    updateCartQuantity,
    clearCart,
  } = useCustomerJobStore();
  
  const { materials, settings } = useAdminStore();
  const { addNotification } = useUIStore();
  
  const [files, setFiles] = useState<FileWithStatus[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const [isProcessing, setIsProcessing] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const geometryHashes = useRef<Set<string>>(new Set());

  const validateFile = (file: File): { valid: boolean; error?: string } => {
    const ext = '.' + file.name.split('.').pop()?.toLowerCase();
    
    if (!ACCEPTED_EXTENSIONS.includes(ext)) {
      return { valid: false, error: `Invalid file type. Accepted: ${ACCEPTED_EXTENSIONS.join(', ')}` };
    }
    
    if (file.size > MAX_FILE_SIZE) {
      return { valid: false, error: `File too large. Maximum size: ${MAX_FILE_SIZE / 1024 / 1024}MB` };
    }
    
    return { valid: true };
  };

  const analyzeFile = async (fileWithStatus: FileWithStatus): Promise<AnalyzedFile | null> => {
    return new Promise((resolve) => {
      let progress = 0;
      const interval = setInterval(() => {
        progress += Math.random() * 30;
        if (progress >= 100) {
          clearInterval(interval);
          
          const mockVolume = 1000 + Math.random() * 50000;
          const mockDim = Math.cbrt(mockVolume);
          const geometryHash = crypto.randomUUID().slice(0, 12);
          
          if (geometryHashes.current.has(geometryHash)) {
            setFiles((prev) =>
              prev.map((f) =>
                f.id === fileWithStatus.id
                  ? { ...f, status: 'duplicate', error: 'Duplicate geometry detected' }
                  : f
              )
            );
            resolve(null);
            return;
          }
          
          geometryHashes.current.add(geometryHash);
          
          const analyzed: AnalyzedFile = {
            id: fileWithStatus.id,
            name: fileWithStatus.file.name,
            size: fileWithStatus.file.size,
            type: '.' + fileWithStatus.file.name.split('.').pop()?.toLowerCase(),
            url: URL.createObjectURL(fileWithStatus.file),
            uploadedAt: new Date(),
            geometryHash,
            volumeMm3: mockVolume,
            surfaceAreaMm2: mockVolume * 0.6,
            boundingBox: [mockDim * 0.8, mockDim * 1.2, mockDim] as [number, number, number],
            triangleCount: Math.floor(mockVolume * 0.1),
            isManifold: true,
            analysisStatus: 'ready',
          };
          
          setFiles((prev) =>
            prev.map((f) =>
              f.id === fileWithStatus.id
                ? { ...f, status: 'ready', analyzed, progress: 100 }
                : f
            )
          );
          
          resolve(analyzed);
        } else {
          setFiles((prev) =>
            prev.map((f) =>
              f.id === fileWithStatus.id ? { ...f, progress } : f
            )
          );
        }
      }, 100);
    });
  };

  const handleFiles = useCallback(async (fileList: FileList | File[]) => {
    const filesArray = Array.from(fileList);
    
    if (files.length + filesArray.length > MAX_FILES) {
      addNotification({
        type: 'error',
        title: 'Upload Error',
        message: `Maximum ${MAX_FILES} files allowed`,
      });
>>>>>>> 0e844a61 (first commit)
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

<<<<<<< HEAD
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

=======
>>>>>>> 0e844a61 (first commit)
    setFiles((prev) => [...prev, ...newFiles]);
    setIsProcessing(true);

    const validFiles = newFiles.filter((f) => f.status === 'analyzing');
    const analyzedFiles: AnalyzedFile[] = [];

    for (const fileWithStatus of validFiles) {
      const analyzed = await analyzeFile(fileWithStatus);
<<<<<<< HEAD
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
    
    if (projects.length === 0) {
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
=======
      if (analyzed) {
        analyzedFiles.push(analyzed);
      }
    }

    if (analyzedFiles.length > 0) {
      addFilesToJob(analyzedFiles);
    }

    setIsProcessing(false);
  }, [files.length, addFilesToJob, addNotification]);

>>>>>>> 0e844a61 (first commit)
  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    handleFiles(e.dataTransfer.files);
  }, [handleFiles]);

  const handleDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(true);
  }, []);

<<<<<<< HEAD
  const handleDragLeave = useCallback(() => { setIsDragging(false); }, []);
=======
  const handleDragLeave = useCallback(() => {
    setIsDragging(false);
  }, []);
>>>>>>> 0e844a61 (first commit)

  const handleFileInputChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) {
      handleFiles(e.target.files);
<<<<<<< HEAD
      e.target.value = ''; // Reset input so same file can be selected again
=======
>>>>>>> 0e844a61 (first commit)
    }
  }, [handleFiles]);

  const handleRemoveFile = (fileId: string) => {
    setFiles((prev) => prev.filter((f) => f.id !== fileId));
<<<<<<< HEAD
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
=======
    // Note: Items are managed by the store, just remove from local files list
>>>>>>> 0e844a61 (first commit)
  };

  const handleConfigChange = (itemId: string, config: any) => {
    updateItemConfig(itemId, config);
    calculateItemPricing(itemId);
  };

<<<<<<< HEAD
  // ── Price calculated → auto-save project & upload file ──────
  const handlePriceCalculated = async (
    itemId: string,
    unitPrice: number,
    totalPrice: number,
    slicerData?: any,
    dfmData?: any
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
                  },
                  pricing: {
                    unitPrice,
                    totalPrice,
                    breakdown: { materialCost: 0, printingCost: 0, finishingCost: 0 },
                    estimatedDays: 2,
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

  // ── Confirm Project Order ──────────────────────────────────────────────
  const handlePlaceProjectOrder = async () => {
    if (!currentJob || currentJob.items.length === 0 || isPlacingOrder) return;

    // Check if any items are still calculating or unpriced
    const unpricedItems = currentJob.items.filter(i => !i.pricing || i.pricing.totalPrice === undefined);
    if (unpricedItems.length > 0) {
      toast({
        title: 'Cannot place order yet',
        description: 'Please wait for all parts to be calculated.',
        variant: 'destructive',
      });
      return;
    }

    setIsPlacingOrder(true);
    try {
      const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

      // Get logged-in user ID if available
      const { useAuthStore } = await import('@/store/authStore');
      const userId = useAuthStore.getState().user?.id || undefined;

      const store = useCustomerJobStore.getState();
      
      // Ensure all blob uploads are finalized
      const itemsPayload = [];
      
      for (const item of currentJob.items) {
        if (item.file.url?.startsWith('blob:') && item.file.rawFile) {
          try {
            toast({ title: 'Finalizing uploads...', description: 'Please wait while we finish uploading your files.' });
            const res = await uploadFiles([item.file.rawFile]);
            const persistentUrl = res.files?.[0]?.url;
            if (persistentUrl) {
              store.updateFileInJob(item.file.id, { url: persistentUrl });
              store.updateItemConfig(item.file.id, { fileUrl: persistentUrl } as any);
              item.config.fileUrl = persistentUrl;
              item.file.url = persistentUrl;
            }
          } catch (e) {
            console.warn('Failed to finalize upload on Confirm:', e);
          }
        }

        const fileUrl =
          item.config.fileUrl ||
          (item.file.url && !item.file.url.startsWith('blob:') ? item.file.url : '') ||
          '';

        const selectedMat = materials.find((m) => m.id === item.config.materialId || m.name === item.config.materialId);
        const selectedInfill = item.config.infillOptionId
          ? infillOptions.find((o) => o.id === item.config.infillOptionId)
          : null;
        const selectedPrecision = item.config.precisionOptionId
          ? precisionOptions.find((o) => o.id === item.config.precisionOptionId)
          : null;

        itemsPayload.push({
          fileName: item.file.name.replace(/\.[^/.]+$/, ''),
          quantity: item.config.quantity,
          unitPrice: item.pricing?.unitPrice || 0,
          totalPrice: item.pricing?.totalPrice || 0,
          materialName: selectedMat?.name || 'PLA',
          color: item.config.color || 'White',
          processName: item.config.selectedProcessKey || 'FDM',
          folderPath: fileUrl,
          infillOptionId: item.config.infillOptionId || null,
          precisionOptionId: item.config.precisionOptionId || null,
          infillLabel: selectedInfill
            ? `${selectedInfill.name} (${selectedInfill.percent}%)`
            : item.config.infillPercent != null ? `Custom (${item.config.infillPercent}%)` : null,
          precisionLabel: selectedPrecision
            ? selectedPrecision.name
            : null,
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
      };

      const res = await fetch(`${BACKEND}/api/customers/confirm-order`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });

      if (!res.ok) {
        throw new Error(`Server returned HTTP ${res.status}`);
      }

      const confirmedOrder = await res.json();

      toast({
        title: 'Project Order Confirmed',
        description: `Project order ${confirmedOrder.orderNumber} has been confirmed. View it in "My Quotes".`,
      });

      // Clear all items since they're confirmed
      for (const item of currentJob.items) {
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
    }
  };

  // ── Get Help → sync project to backend ────
  const handleGetHelp = async (itemId: string) => {
    setSubmittingHelpId(itemId);
    try {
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
          };
        });

        projectId = addProject({
          status: 'needs_help',
          items: projectItems,
          totalPrice: projectTotalPrice,
        });
        setActiveSessionProject(projectId);
      } else {
        // Ensure status is needs_help
        updateProject(projectId, { status: 'needs_help' });
        const proj = projects.find((p) => p.id === projectId);
        if (proj?.backendId) {
          await patchBackend(projectId, { status: 'needs_help' });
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
    const loadProjectData = async () => {
      if (!activeSessionProjectId) return;

      const { projects, fetchProjectFromBackend } = useProjectStore.getState();
      
      // CRITICAL FIX: If we JUST auto-created the project and updated currentJob's ID to match, 
      // do NOT reload it from local storage! Reloading strips the physical file (rawFile) from memory.
      if (useCustomerJobStore.getState().currentJob?.id === activeSessionProjectId) {
        return;
      }

      // Wait until materials are loaded from the backend before trying to reconstruct the job
      if (materials.length === 0) {
        return;
      }

      const localProj = projects.find((p) => p.id === activeSessionProjectId || p.backendId === activeSessionProjectId);

      // Helper to reconstruct items and update job store
      const applyProjectToJobStore = async (projData: any) => {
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
              volumeMm3: item.volumeMm3 || 0,
              surfaceAreaMm2: item.surfaceAreaMm2 || 0,
              boundingBox: item.boundingBox || [0, 0, 0],
              triangleCount: item.triangleCount || 0,
              isManifold: item.isManifold ?? true,
              geometryHash: '',
              analysisStatus: 'ready' as const,
              slicer: item.slicer,
              dfm: item.dfm,
            },
            config: {
              materialId: mat?.id || (materials[0]?.id || '1'),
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

        // Set the state in job store
        useCustomerJobStore.setState({
          currentJob: {
            id: activeSessionProjectId,
            status: projData.status || 'configuring',
            items: dedupeById(reconstructedItems),
            createdAt: new Date(projData.savedAt || new Date()),
            updatedAt: new Date(),
          }
        });
      };

      // 1. If we have the project locally in memory, load it instantly!
      if (localProj) {
        applyProjectToJobStore(localProj);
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

        if (activeProj) {
          await applyProjectToJobStore(activeProj);
        }
      } catch (err) {
        console.error('Error fetching project details from backend:', err);
      } finally {
        setIsLoadingProject(false);
      }
    };

    loadProjectData();
  }, [activeSessionProjectId, materials]);

  // ── Sync job items with projectStore automatically ───────────
  useEffect(() => {
    if (!currentJob) {
      // Job not loaded yet, don't auto-clear project status
      return;
    }

    const jobItems = currentJob.items;
    const storeState = useProjectStore.getState();
    const sessionProjectId = storeState.activeSessionProjectId;
    const projectExists = storeState.projects.some((p) => p.id === sessionProjectId);

    if (jobItems.length === 0) {
      if (sessionProjectId && projectExists) {
        updateProject(sessionProjectId, {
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
      };
    });

    if (!sessionProjectId || !projectExists) {
      const newId = addProject({
        name: currentJob?.name,
        status: 'configuring',
        items: projectItems,
        totalPrice: projectTotalPrice,
      });
      useCustomerJobStore.setState((state) => ({
        currentJob: state.currentJob ? { ...state.currentJob, id: newId } : null
      }));
      setActiveSessionProject(newId);
    } else {
      updateProject(sessionProjectId, {
        items: projectItems,
        totalPrice: projectTotalPrice,
      });
    }
  }, [currentJob, materials, addProject, updateProject, setActiveSessionProject, removeProject]);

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
                  <p className="text-[11px] sm:text-xs text-muted-foreground max-w-2xl mx-auto leading-relaxed font-sans mb-1">
                    Supported file formats: {ACCEPTED_EXTENSIONS.join(', ')}
                  </p>
                  <p className="text-[10px] sm:text-[11px] text-muted-foreground font-mono tracking-wider uppercase font-semibold">Maximum file size: {MAX_FILE_SIZE / 1024 / 1024}MB</p>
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
                          className="bg-transparent text-sm text-foreground outline-none border-b border-primary/30 pb-0.5 cursor-pointer max-w-[150px] truncate"
                          onChange={(e) => handleBulkApplyMaterial(e.target.value)}
                          value=""
                        >
                          <option value="" disabled>Apply Material...</option>
                          {materials.map(m => (
                            <option key={m.id} value={m.id}>{m.name}</option>
                          ))}
                        </select>
                        
                        <select 
                          className="bg-transparent text-sm text-foreground outline-none border-b border-primary/30 pb-0.5 cursor-pointer max-w-[150px] truncate"
                          onChange={(e) => handleBulkApplyInfill(Number(e.target.value))}
                          value=""
                        >
                          <option value="" disabled>Apply Infill...</option>
                          {infillOptions.map(o => (
                            <option key={o.id} value={o.percent}>{o.percent}%</option>
                          ))}
                        </select>
                        
                        <button 
                          onClick={() => setSelectedForBulk(new Set())}
                          className="p-1 hover:bg-primary/20 rounded-md transition-colors text-primary"
                        >
                          <X className="w-4 h-4" />
                        </button>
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
                        processes={processes}
                        applicationCategoryId={item.config.applicationCategoryId ?? null}
                        subApplicationId={item.config.subApplicationId ?? null}
                        selectedProcessKey={item.config.selectedProcessKey ?? null}
                        unitPrice={item.pricing?.unitPrice}
                        totalPrice={item.pricing?.totalPrice}
                        onRemove={() => handleRemoveFile(item.file.id)}
                        onConfigChange={(config) => handleConfigChange(item.id, config)}
                        onPriceCalculated={(u, t, s, d) => handlePriceCalculated(item.id, u, t, s, d)}
                        onSlicerAnalyzed={(slicer) => updateFileInJob(item.id, { slicer })}
                        onPlaceOrder={() => {}}
                        onGetHelp={() => handleGetHelp(item.id)}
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
=======
  const handleAddToCart = (itemId: string) => {
    addToCart([itemId]);
    addNotification({
      type: 'success',
      title: 'Success',
      message: 'Added to cart',
    });
  };

  const handleCheckout = () => {
    navigate('/checkout');
  };

  const jobItems = currentJob?.items || [];
  const colors = ['White', 'Black', 'Red', 'Blue', 'Green', 'Yellow', 'Orange'];

  // Convert cart items for StickyCartSummary
  const cartItems = cart.map((cartItem) => {
    const jobItem = jobItems.find((item) => item.id === cartItem.jobItemId);
    const material = materials.find((m) => m.id === jobItem?.config.materialId);
    
    return {
      id: cartItem.jobItemId,
      name: jobItem?.file.name.replace(/\.[^/.]+$/, '') || '',
      thumbnailUrl: jobItem?.file.url,
      quantity: cartItem.quantity,
      unitPrice: jobItem?.pricing?.unitPrice || 0,
      totalPrice: jobItem?.pricing?.totalPrice || 0,
      material: material?.name || 'PLA',
      color: jobItem?.config.color || 'White',
    };
  });

  return (
    <div className="min-h-screen bg-[#0a0a0a] pb-32">
      {/* Header */}
      <div className="bg-[#111] border-b border-[#222] sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-4 py-4">
          <h1 className="text-2xl font-bold text-white">Get Instant Quote</h1>
          <p className="text-sm text-gray-400 mt-1">
            Upload your 3D files, configure, and order
          </p>
        </div>
      </div>

      <div className="max-w-7xl mx-auto px-4 py-8">
        {/* Upload Zone - Always visible */}
        <div
          onDrop={handleDrop}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          className={cn(
            'border-2 border-dashed rounded-xl p-8 text-center transition-all mb-8',
            isDragging
              ? 'border-primary bg-primary/10'
              : 'border-[#333] bg-[#1a1a1a] hover:border-[#444]'
          )}
        >
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept={ACCEPTED_EXTENSIONS.join(',')}
            onChange={handleFileInputChange}
            className="hidden"
          />
          
          <div className="flex flex-col items-center gap-4">
            <div className="w-16 h-16 rounded-full bg-primary/20 flex items-center justify-center">
              <Upload className="h-8 w-8 text-primary" />
            </div>
            
            <div>
              <p className="text-lg font-semibold text-white mb-1">
                Drag and drop files or Click to upload
              </p>
              <p className="text-sm text-gray-400">
                Supported file formats: {ACCEPTED_EXTENSIONS.join(', ')}
              </p>
              <p className="text-xs text-gray-500 mt-1">
                3D Printing, 3D CNC, 3D Laser Cutting
              </p>
              <p className="text-xs text-gray-500">
                Maximum file size: {MAX_FILE_SIZE / 1024 / 1024}MB
              </p>
            </div>
            
            <button
              onClick={() => fileInputRef.current?.click()}
              className="px-6 py-2.5 bg-primary text-primary-foreground rounded-lg font-medium hover:opacity-90 transition-all"
            >
              Choose Files
            </button>
          </div>
        </div>

        {/* Parts Grid */}
        {jobItems.length > 0 && (
          <div>
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-lg font-semibold text-white">
                Configure Your Parts ({jobItems.length})
              </h2>
              {isProcessing && (
                <div className="flex items-center gap-2 text-sm text-gray-400">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Analyzing files...
>>>>>>> 0e844a61 (first commit)
                </div>
              )}
            </div>

<<<<<<< HEAD
            {jobItems.length > 0 && (
              <div className="mt-8 pt-6 border-t border-border flex justify-end px-2">
                <button
                  onClick={handlePlaceProjectOrder}
                  disabled={isPlacingOrder || jobItems.some(i => !i.pricing || i.pricing.totalPrice === undefined)}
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
              onClick={() => setSelectedPromptOption('existing')}
              className={cn(
                'flex flex-col text-left p-4 rounded-xl border transition-all duration-300 relative group overflow-hidden bg-secondary/60',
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
                value={targetProjectId}
                onChange={(e) => setTargetProjectId(e.target.value)}
                className="w-full px-3.5 py-2.5 bg-secondary/80 border border-border rounded-xl text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-primary focus:border-transparent cursor-pointer font-medium"
              >
                {currentJob && !projects.some((p) => p.id === currentJob.id) && (
                  <option key={currentJob.id} value={currentJob.id}>
                    {currentJob.name || 'Current Project'} ({currentJob.items?.length || 0} {currentJob.items?.length === 1 ? 'part' : 'parts'})
                  </option>
                )}
                {projects.map((proj) => (
                  <option key={proj.id} value={proj.id}>
                    {proj.name} ({proj.items?.length || 0} {proj.items?.length === 1 ? 'part' : 'parts'})
                  </option>
                ))}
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
=======
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
              {jobItems.map((item) => {
                const material = materials.find((m) => m.id === item.config.materialId);
                
                return (
                  <InlinePartCard
                    key={item.id}
                    id={item.id}
                    name={item.file.name.replace(/\.[^/.]+$/, '')}
                    thumbnailUrl={item.file.url}
                    status={item.file.analysisStatus === 'ready' ? 'ready' : item.file.analysisStatus === 'error' ? 'error' : 'analyzing'}
                    boundingBox={item.file.boundingBox}
                    materialId={item.config.materialId}
                    materials={materials}
                    color={item.config.color}
                    colors={colors}
                    infillPercent={item.config.infillPercent}
                    quantity={item.config.quantity}
                    unitPrice={item.pricing?.unitPrice}
                    totalPrice={item.pricing?.totalPrice}
                    onRemove={() => handleRemoveFile(item.file.id)}
                    onConfigChange={(config) => handleConfigChange(item.id, config)}
                    onAddToCart={() => handleAddToCart(item.id)}
                  />
                );
              })}
            </div>
          </div>
        )}

        {/* Empty State */}
        {jobItems.length === 0 && !isProcessing && (
          <div className="text-center py-16">
            <div className="w-20 h-20 mx-auto bg-[#1a1a1a] rounded-full flex items-center justify-center mb-4">
              <FileText className="h-10 w-10 text-gray-600" />
            </div>
            <h3 className="text-lg font-semibold text-white mb-2">
              No files uploaded yet
            </h3>
            <p className="text-sm text-gray-500">
              Upload your 3D files to get started
            </p>
          </div>
        )}
      </div>

      {/* Sticky Cart Summary */}
      <StickyCartSummary
        items={cartItems}
        onRemoveItem={removeFromCart}
        onUpdateQuantity={updateCartQuantity}
        onCheckout={handleCheckout}
        onClearCart={clearCart}
      />
>>>>>>> 0e844a61 (first commit)
    </div>
  );
}
