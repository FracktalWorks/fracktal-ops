import { useState, useCallback, useRef, useEffect } from 'react';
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
                </div>
              )}
            </div>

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
    </div>
  );
}
