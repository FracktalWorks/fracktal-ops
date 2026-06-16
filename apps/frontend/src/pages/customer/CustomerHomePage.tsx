import { useState, useCallback, useRef, useEffect } from 'react';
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
  ShoppingCart,
  Package,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { analyzeSTLFile } from '@/lib/stlAnalyzer';
import { uploadFiles } from '@/lib/api';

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

export default function CustomerHomePage() {
  const navigate = useNavigate();
  const { 
    currentJob, 
    addFilesToJob, 
    removeFileFromJob,
    updateItemConfig, 
    calculateItemPricing,
    addToCart,
    cart,
  } = useCustomerJobStore();
  
  const { materials } = useAdminStore();
  const { addNotification } = useUIStore();
  const { saveProject } = useProjectStore();
  
  const [files, setFiles] = useState<FileWithStatus[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const [isProcessing, setIsProcessing] = useState(false);
  const [isCartBouncing, setIsCartBouncing] = useState(false);
  const [enteringCardIds, setEnteringCardIds] = useState<Set<string>>(new Set());
  const fileInputRef = useRef<HTMLInputElement>(null);
  const cartButtonRef = useRef<HTMLButtonElement>(null);
  const geometryHashes = useRef<Set<string>>(new Set());
  const previousItemIdsRef = useRef<string[]>([]);
  const [active3DId, setActive3DId] = useState<string | null>(null);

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
    // Show initial progress
    setFiles((prev) =>
      prev.map((f) =>
        f.id === fileWithStatus.id ? { ...f, progress: 20 } : f
      )
    );

    try {
      // 1. Try uploading to backend to get the real URL & slicer analysis
      setFiles((prev) =>
        prev.map((f) =>
          f.id === fileWithStatus.id ? { ...f, progress: 40 } : f
        )
      );

      let fileInfo: any = null;
      try {
        const uploadRes = await uploadFiles([fileWithStatus.file]);
        if (uploadRes && uploadRes.files && uploadRes.files.length > 0) {
          fileInfo = uploadRes.files[0];
        }
      } catch (uploadErr) {
        console.warn('Backend file upload failed, falling back to local analysis:', uploadErr);
      }

      setFiles((prev) =>
        prev.map((f) =>
          f.id === fileWithStatus.id ? { ...f, progress: 70 } : f
        )
      );

      // 2. If backend analysis succeeded, use its analysis (geometry + slicer)
      if (fileInfo && fileInfo.analysis) {
        const { geometry, slicer } = fileInfo.analysis;

        // Check for duplicates using geometry hash
        if (geometryHashes.current.has(geometry.geometryHash)) {
          setFiles((prev) =>
            prev.map((f) =>
              f.id === fileWithStatus.id
                ? { ...f, status: 'duplicate', error: 'Duplicate geometry detected' }
                : f
            )
          );
          return null;
        }

        geometryHashes.current.add(geometry.geometryHash);

        const analyzed: AnalyzedFile = {
          id: fileWithStatus.id,
          name: fileWithStatus.file.name,
          size: fileWithStatus.file.size,
          type: '.' + fileWithStatus.file.name.split('.').pop()?.toLowerCase(),
          url: fileInfo.url, // Supabase public URL
          uploadedAt: new Date(),
          rawFile: fileWithStatus.file,
          geometryHash: geometry.geometryHash,
          volumeMm3: geometry.volumeMm3,
          surfaceAreaMm2: geometry.surfaceAreaMm2,
          boundingBox: geometry.boundingBox as [number, number, number],
          triangleCount: geometry.triangleCount,
          isManifold: geometry.isManifold,
          analysisStatus: 'ready',
          slicer: slicer,
        };

        setFiles((prev) =>
          prev.map((f) =>
            f.id === fileWithStatus.id
              ? { ...f, status: 'ready', analyzed, progress: 100 }
              : f
          )
        );

        return analyzed;
      }

      // 3. Fallback to client-side STL analysis if backend failed or analysis is null (e.g. non-STL)
      const result = await analyzeSTLFile(fileWithStatus.file);

      // Check for duplicates using real geometry hash
      if (geometryHashes.current.has(result.geometryHash)) {
        setFiles((prev) =>
          prev.map((f) =>
            f.id === fileWithStatus.id
              ? { ...f, status: 'duplicate', error: 'Duplicate geometry detected' }
              : f
          )
        );
        return null;
      }

      geometryHashes.current.add(result.geometryHash);

      const analyzedFallback: AnalyzedFile = {
        id: fileWithStatus.id,
        name: fileWithStatus.file.name,
        size: fileWithStatus.file.size,
        type: '.' + fileWithStatus.file.name.split('.').pop()?.toLowerCase(),
        url: fileInfo?.url || URL.createObjectURL(fileWithStatus.file),
        uploadedAt: new Date(),
        rawFile: fileWithStatus.file,
        geometryHash: result.geometryHash,
        volumeMm3: result.volumeMm3,
        surfaceAreaMm2: result.surfaceAreaMm2,
        boundingBox: result.boundingBox,
        triangleCount: result.triangleCount,
        isManifold: result.isManifold,
        analysisStatus: 'ready',
      };

      setFiles((prev) =>
        prev.map((f) =>
          f.id === fileWithStatus.id
            ? { ...f, status: 'ready', analyzed: analyzedFallback, progress: 100 }
            : f
        )
      );

      return analyzedFallback;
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

  const handleFiles = useCallback(async (fileList: FileList | File[]) => {
    const filesArray = Array.from(fileList);
    
    if (files.length + filesArray.length > MAX_FILES) {
      addNotification({
        type: 'error',
        title: 'Upload Error',
        message: `Maximum ${MAX_FILES} files allowed`,
      });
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
      if (analyzed) {
        analyzedFiles.push(analyzed);
      }
    }

    if (analyzedFiles.length > 0) {
      addFilesToJob(analyzedFiles);
    }

    setIsProcessing(false);
  }, [files.length, addFilesToJob, addNotification]);

  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    handleFiles(e.dataTransfer.files);
  }, [handleFiles]);

  const handleDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(true);
  }, []);

  const handleDragLeave = useCallback(() => {
    setIsDragging(false);
  }, []);

  const handleFileInputChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) {
      handleFiles(e.target.files);
    }
  }, [handleFiles]);

  const handleRemoveFile = (fileId: string) => {
    setFiles((prev) => prev.filter((f) => f.id !== fileId));
    // Note: Items are managed by the store, just remove from local files list
  };

  const handleConfigChange = (itemId: string, config: any) => {
    updateItemConfig(itemId, config);
    calculateItemPricing(itemId);
  };

  const handleAddToCart = (itemId: string) => {
    addToCart([itemId]);
    removeFileFromJob(itemId);
    addNotification({
      type: 'success',
      title: 'Success',
      message: 'Added to cart',
    });
  };

  const handleCalculate = (itemId: string, allPassed = false) => {
    const item = currentJob?.items.find((i) => i.id === itemId);
    if (!item) return;
    const material = materials.find((m) => m.id === item.config.materialId);
    saveProject({
      jobItemId: itemId,
      fileName: item.file.name.replace(/\.[^/.]+$/, ''),
      materialName: material?.name ?? 'Unknown',
      color: item.config.color ?? 'White',
      quantity: item.config.quantity,
      infillPercent: item.config.infillPercent,
      allPassed,
    });
  };

  const getCartTargetRect = useCallback(() => {
    return cartButtonRef.current?.getBoundingClientRect() ?? null;
  }, []);

  const triggerCartBounce = useCallback(() => {
    setIsCartBouncing(true);
    window.setTimeout(() => {
      setIsCartBouncing(false);
    }, 420);
  }, []);

  const jobItems = currentJob?.items || [];
  const colors = ['White', 'Black', 'Red', 'Blue', 'Green', 'Yellow', 'Orange'];

  // Build cart summary from the snapshot stored in cart state
  const cartItems = cart.map((cartItem) => {
    const jobItem = cartItem.jobItem;
    const material = materials.find((m) => m.id === jobItem.config.materialId);
    
    return {
      id: cartItem.jobItemId,
      name: jobItem.file.name.replace(/\.[^/.]+$/, ''),
      thumbnailUrl: jobItem.file.url,
      quantity: cartItem.quantity,
      unitPrice: cartItem.unitPrice,
      totalPrice: cartItem.totalPrice,
      material: material?.name || 'PLA',
      color: jobItem.config.color || 'White',
    };
  });

  const subtotal = cartItems.reduce((sum, item) => sum + item.totalPrice, 0);
  const tax = subtotal * 0.18;
  const total = subtotal + tax;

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

  return (
    <div className="min-h-screen bg-[#0a0a0a] pb-32">
      <button
        onClick={() => navigate('/checkout')}
        ref={cartButtonRef}
        className={cn(
          'fixed left-0 top-1/2 z-50 flex -translate-y-1/2 items-center gap-2 rounded-r-xl border border-l-0 border-[#ff806b] bg-[#ff5b43] px-3 py-3 text-white shadow-xl transition-all hover:brightness-110',
          isCartBouncing && 'animate-cart-bounce',
          cartItems.length === 0 && 'opacity-70'
        )}
      >
        <div className="relative">
          <ShoppingCart className="h-4 w-4" />
          <span className="absolute -top-2 -right-2 flex h-4 min-w-4 items-center justify-center rounded-full bg-white px-1 text-[10px] font-bold text-[#ff5b43]">
            {cartItems.length}
          </span>
        </div>
        <span className="text-[10px] font-bold uppercase tracking-wider">Cart</span>
      </button>

      {/* Header */}
      <div className="bg-[#111] border-b border-[#222] sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-4 py-4">
          <div>
            <h1 className="text-2xl font-bold text-white">Get Instant Quote</h1>
            <p className="text-sm text-gray-400 mt-1">
              Upload your 3D files, configure, and order
            </p>
          </div>
        </div>
      </div>

      <div className="max-w-7xl mx-auto px-4 py-8">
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
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 gap-6 md:grid-cols-2 xl:grid-cols-3">
              {jobItems.map((item) => {
                return (
                  <div
                    key={item.id}
                    className={cn(enteringCardIds.has(item.id) && 'animate-part-card-enter')}
                  >
                    <InlinePartCard
                      id={item.id}
                      name={item.file.name.replace(/\.[^/.]+$/, '')}
                      thumbnailUrl={item.file.url}
                      status={item.file.analysisStatus === 'ready' ? 'ready' : item.file.analysisStatus === 'error' ? 'error' : 'analyzing'}
                      boundingBox={item.file.boundingBox}
                      volumeMm3={item.file.volumeMm3}
                      isManifold={item.file.isManifold}
                      slicer={item.file.slicer}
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
                      onCalculate={(passed) => handleCalculate(item.id, passed)}
                      getCartTargetRect={getCartTargetRect}
                      onCartReceipt={triggerCartBounce}
                      show3D={active3DId === item.id}
                      onShow3DChange={(show) => setActive3DId(show ? item.id : null)}
                    />
                  </div>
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
    </div>
  );
}
