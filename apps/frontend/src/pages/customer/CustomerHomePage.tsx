import { useState, useCallback, useRef, useEffect } from 'react';
import { toast } from '@/hooks/use-toast';
import { useNavigate } from 'react-router-dom';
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
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { analyzeSTLFile } from '@/lib/stlAnalyzer';
import { uploadFiles } from '@/lib/api';
import { PROCESS_LABELS, type ProcessKey } from '@/lib/applicationMapping';

const ACCEPTED_EXTENSIONS = ['.stl', '.step', '.stp', '.3mf', '.obj', '.iges', '.igs'];
const MAX_FILES = 50;
const MAX_FILE_SIZE = 40 * 1024 * 1024; // 40MB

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
  } = useCustomerJobStore();

  const { materials, processes } = useAdminStore();
  const { addNotification } = useUIStore();
  const {
    projects,
    addProject,
    updateProject,
    removeProject,
    syncToBackend,
    activeSessionProjectId,
    setActiveSessionProject,
  } = useProjectStore();

  const [files, setFiles] = useState<FileWithStatus[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const [isProcessing, setIsProcessing] = useState(false);
  const [enteringCardIds, setEnteringCardIds] = useState<Set<string>>(new Set());
  const [active3DId, setActive3DId] = useState<string | null>(null);
  const [submittingHelpId, setSubmittingHelpId] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const geometryHashes = useRef<Set<string>>(new Set());
  const previousItemIdsRef = useRef<string[]>([]);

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
        prev.map((f) => f.id === fileWithStatus.id ? { ...f, progress: 30 } : f)
      );

      const result = await analyzeSTLFile(fileWithStatus.file);

      setFiles((prev) =>
        prev.map((f) => f.id === fileWithStatus.id ? { ...f, progress: 80 } : f)
      );

      // TODO: re-enable duplicate detection after testing
      // if (geometryHashes.current.has(result.geometryHash)) {
      //   setFiles((prev) =>
      //     prev.map((f) =>
      //       f.id === fileWithStatus.id
      //         ? { ...f, status: 'duplicate', error: 'Duplicate geometry detected' }
      //         : f
      //     )
      //   );
      //   return null;
      // }

      geometryHashes.current.add(result.geometryHash);
      const localBlobUrl = URL.createObjectURL(fileWithStatus.file);

      const analyzed: AnalyzedFile = {
        id:             fileWithStatus.id,
        name:           fileWithStatus.file.name,
        size:           fileWithStatus.file.size,
        type:           '.' + fileWithStatus.file.name.split('.').pop()?.toLowerCase(),
        url:            localBlobUrl,
        uploadedAt:     new Date(),
        rawFile:        fileWithStatus.file,
        geometryHash:   result.geometryHash,
        volumeMm3:      result.volumeMm3,
        surfaceAreaMm2: result.surfaceAreaMm2,
        boundingBox:    result.boundingBox,
        triangleCount:  result.triangleCount,
        isManifold:     result.isManifold,
        analysisStatus: 'ready',
      };

      setFiles((prev) =>
        prev.map((f) =>
          f.id === fileWithStatus.id
            ? { ...f, status: 'ready', analyzed, progress: 100 }
            : f
        )
      );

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

  // ── Handle incoming files ────────────────────────────────────
  const handleFiles = useCallback(async (fileList: FileList | File[]) => {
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

    setFiles((prev) => [...prev, ...newFiles]);
    setIsProcessing(true);

    const validFiles = newFiles.filter((f) => f.status === 'analyzing');
    const analyzedFiles: AnalyzedFile[] = [];

    for (const fileWithStatus of validFiles) {
      const analyzed = await analyzeFile(fileWithStatus);
      if (analyzed) analyzedFiles.push(analyzed);
    }

    if (analyzedFiles.length > 0) {
      addFilesToJob(analyzedFiles);
    }

    setIsProcessing(false);
  }, [files.length, addFilesToJob, addNotification]);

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

  const handleConfigChange = (itemId: string, config: any) => {
    updateItemConfig(itemId, config);
    calculateItemPricing(itemId);
  };

  // ── Price calculated → auto-save project & upload file ──────
  const handlePriceCalculated = async (
    itemId: string,
    unitPrice: number,
    totalPrice: number
  ) => {
    const item = currentJob?.items.find((i) => i.id === itemId);
    if (!item) return;

    // 1. Save the real slicer price into the store immediately so
    //    addToCart (called by Place Order) picks it up.
    updateItemPricing(itemId, { unitPrice, totalPrice });

    // 2. Upload file to Supabase storage in background
    if (item.file.rawFile) {
      try {
        const res = await uploadFiles([item.file.rawFile]);
        const fileUrl = (res as any)?.[0]?.url ?? undefined;
        if (fileUrl) {
          updateItemConfig(itemId, { fileUrl } as any);
        }
      } catch (err) {
        console.warn('Background upload failed:', err);
      }
    }

    // Pricing is managed in InlinePartCard local state (calcResult); no store update needed.
  };

  // ── Place Order ──────────────────────────────────────────────
  const handlePlaceOrder = (itemId: string) => {
    const item = currentJob?.items.find((i) => i.id === itemId);
    if (!item) return;
    
    // Add item to cart
    useCustomerJobStore.getState().addToCart([itemId]);
    
    toast({
      title: 'Added to Checkout',
      description: `${item.file.name.replace(/\.[^/.]+$/, '')} is ready for checkout.`,
    });
    
    navigate('/checkout');
  };

  // ── Get Help → sync project to backend ────
  const handleGetHelp = async (itemId: string) => {
    setSubmittingHelpId(itemId);
    try {
      let projectId = useProjectStore.getState().activeSessionProjectId;
      const projectExists = useProjectStore.getState().projects.some((p) => p.id === projectId);

      if (!projectId || !projectExists) {
        // Fallback: Create the project dynamically if it doesn't exist yet
        const jobItems = currentJob?.items || [];
        let projectTotalPrice = 0;
        const projectItems = jobItems.map((i) => {
          const mat = materials.find((m) => m.id === i.config.materialId);
          const processKey = i.config.selectedProcessKey;
          const processLabel = processKey ? (PROCESS_LABELS[processKey as ProcessKey] ?? processKey) : undefined;
          
          if (i.pricing?.totalPrice) projectTotalPrice += i.pricing.totalPrice;

          return {
            id: i.id,
            fileName: i.file.name.replace(/\.[^/.]+$/, ''),
            materialName: mat?.name ?? 'Unknown',
            processName: 'FDM',
            applicationCategory: i.config.applicationCategoryId ?? undefined,
            subApplication: i.config.subApplicationId ?? undefined,
            color: i.config.color,
            infillPercent: i.config.infillPercent,
            quantity: i.config.quantity,
            unitPrice: i.pricing?.unitPrice,
            totalPrice: i.pricing?.totalPrice,
            fileUrl: i.config.fileUrl || i.file.url,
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
      }

      // Sync to backend
      await syncToBackend(projectId);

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
  const jobItems = currentJob?.items || [];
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
    if (activeSessionProjectId) {
      const activeProj = projects.find((p) => p.id === activeSessionProjectId);
      if (activeProj) {
        const storeCurrentJob = useCustomerJobStore.getState().currentJob;
        if (!storeCurrentJob || storeCurrentJob.id !== activeSessionProjectId) {
          const reconstructedItems = activeProj.items.map((item) => {
            const mat = materials.find((m) => m.name === item.materialName);
            return {
              id: item.id || crypto.randomUUID(),
              file: {
                id: item.id || crypto.randomUUID(),
                name: item.fileName + '.stl',
                size: 0,
                type: '.stl',
                url: item.fileUrl || '',
                uploadedAt: new Date(),
                volumeMm3: 0,
                surfaceAreaMm2: 0,
                boundingBox: [0, 0, 0] as [number, number, number],
                triangleCount: 0,
                isManifold: true,
                geometryHash: '',
                analysisStatus: 'ready',
              },
              config: {
                materialId: mat?.id || '1',
                color: item.color || 'White',
                infillPercent: item.infillPercent ?? 20,
                precisionId: '2',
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
              addedAt: new Date(),
              pricing: item.unitPrice && item.totalPrice ? {
                unitPrice: item.unitPrice,
                totalPrice: item.totalPrice,
                breakdown: { materialCost: 0, printingCost: 0, finishingCost: 0 },
                estimatedDays: 2,
              } : undefined,
            };
          });

          useCustomerJobStore.setState({
            currentJob: {
              id: activeSessionProjectId,
              status: 'draft',
              items: reconstructedItems,
              createdAt: new Date(activeProj.savedAt),
              updatedAt: new Date(),
            }
          });
        }
      }
    }
  }, [activeSessionProjectId, projects, materials]);

  // ── Sync job items with projectStore automatically ───────────
  useEffect(() => {
    const jobItems = currentJob?.items || [];
    const storeState = useProjectStore.getState();
    const sessionProjectId = storeState.activeSessionProjectId;
    const projectExists = storeState.projects.some((p) => p.id === sessionProjectId);

    if (jobItems.length === 0) {
      if (sessionProjectId && projectExists) {
        removeProject(sessionProjectId);
        setActiveSessionProject(null);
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
        fileName: i.file.name.replace(/\.[^/.]+$/, ''),
        materialName: mat?.name ?? 'Unknown',
        processName: 'FDM',
        applicationCategory: i.config.applicationCategoryId ?? undefined,
        subApplication: i.config.subApplicationId ?? undefined,
        color: i.config.color,
        infillPercent: i.config.infillPercent,
        quantity: i.config.quantity,
        unitPrice: i.pricing?.unitPrice,
        totalPrice: i.pricing?.totalPrice,
        fileUrl: i.config.fileUrl || i.file.url,
      };
    });

    if (!sessionProjectId || !projectExists) {
      const newId = addProject({
        status: 'needs_help',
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
  }, [currentJob?.items, materials, addProject, updateProject, setActiveSessionProject, removeProject]);

  return (
    <div className="min-h-screen bg-[#0a0a0a] pb-32">

      {/* Header */}
      <div className="bg-[#111] border-b border-[#222] sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-4 py-4 flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold text-white">Get Instant Quote</h1>
            <p className="text-sm text-gray-400 mt-1">
              Upload your 3D files, configure, and order
            </p>
          </div>
          <button
            onClick={() => fileInputRef.current?.click()}
            className="flex items-center gap-2 px-4 py-2 bg-primary/20 hover:bg-primary/30 border border-primary/30 text-primary rounded-lg text-sm font-semibold transition-all shrink-0"
          >
            <Upload className="h-4 w-4" />
            Upload Files
          </button>
        </div>
      </div>

      <div className="max-w-7xl mx-auto px-4 py-8">
        {/* Drop zone */}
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
              <p className="text-xs text-gray-500 mt-1">Maximum file size: {MAX_FILE_SIZE / 1024 / 1024}MB</p>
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
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 gap-6 md:grid-cols-2 xl:grid-cols-3">
              {jobItems.map((item) => (
                <div
                  key={item.id}
                  className={cn(enteringCardIds.has(item.id) && 'animate-part-card-enter')}
                >
                  <InlinePartCard
                    id={item.id}
                    name={item.file.name.replace(/\.[^/.]+$/, '')}
                    thumbnailUrl={item.file.url}
                    rawFile={item.file.rawFile}
                    status={(!item.file.analysisStatus || item.file.analysisStatus === 'ready') ? 'ready' : item.file.analysisStatus === 'error' ? 'error' : 'analyzing'}
                    boundingBox={item.file.boundingBox}
                    volumeMm3={item.file.volumeMm3}
                    isManifold={item.file.isManifold}
                    slicer={item.file.slicer}
                    materialId={item.config.materialId}
                    materialName={materials.find((m) => m.id === item.config.materialId)?.name ?? 'PLA'}
                    materials={materials}
                    color={item.config.color}
                    colors={colors}
                    infillPercent={item.config.infillPercent}
                    precisionId={item.config.precisionId}
                    quantity={item.config.quantity}
                    processes={processes}
                    applicationCategoryId={item.config.applicationCategoryId ?? null}
                    subApplicationId={item.config.subApplicationId ?? null}
                    selectedProcessKey={item.config.selectedProcessKey ?? null}
                    unitPrice={item.pricing?.unitPrice}
                    totalPrice={item.pricing?.totalPrice}
                    onRemove={() => handleRemoveFile(item.file.id)}
                    onConfigChange={(config) => handleConfigChange(item.id, config)}
                    onPriceCalculated={(u, t) => handlePriceCalculated(item.id, u, t)}
                    onPlaceOrder={() => handlePlaceOrder(item.id)}
                    onGetHelp={() => handleGetHelp(item.id)}
                    isHelpLoading={submittingHelpId === item.id}
                    show3D={active3DId === item.id}
                    onShow3DChange={(show) => setActive3DId(show ? item.id : null)}
                  />
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Empty State */}
        {jobItems.length === 0 && !isProcessing && (
          <div className="text-center py-16">
            <div className="w-20 h-20 mx-auto bg-[#1a1a1a] rounded-full flex items-center justify-center mb-4">
              <FileText className="h-10 w-10 text-gray-600" />
            </div>
            <h3 className="text-lg font-semibold text-white mb-2">No files uploaded yet</h3>
            <p className="text-sm text-gray-500">Upload your 3D files to get started</p>
          </div>
        )}
      </div>
    </div>
  );
}
