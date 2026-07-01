import { useState, useCallback, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useAdminStore } from '@/store/adminStore';
import { useUIStore } from '@/store/uiStore';
import type { AnalyzedFile } from '@/types/customer';
import {
  Upload,
  FileText,
  X,
  CheckCircle,
  AlertCircle,
  Loader2,
  ArrowRight,
  Info,
  Trash2,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { analyzeSTLFile } from '@/lib/stlAnalyzer';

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

export default function UploadPage() {
  const navigate = useNavigate();
  const { addFilesToJob, currentJob } = useCustomerJobStore();
  const { settings } = useAdminStore();
  const { addNotification } = useUIStore();
  
  const [files, setFiles] = useState<FileWithStatus[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const [isProcessing, setIsProcessing] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Track geometry hashes for duplicate detection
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
    // Show initial progress
    setFiles((prev) =>
      prev.map((f) =>
        f.id === fileWithStatus.id ? { ...f, progress: 20 } : f
      )
    );

    try {
      // Perform real STL analysis
      const result = await analyzeSTLFile(fileWithStatus.file);

      // Update progress to 80% after analysis
      setFiles((prev) =>
        prev.map((f) =>
          f.id === fileWithStatus.id ? { ...f, progress: 80 } : f
        )
      );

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

      // Upload file to Supabase immediately so we have a persistent URL
      let finalUrl = URL.createObjectURL(fileWithStatus.file);
      try {
        setFiles((prev) =>
          prev.map((f) => f.id === fileWithStatus.id ? { ...f, progress: 85 } : f)
        );
        const { uploadFiles } = await import('@/lib/api');
        const uploadRes = await uploadFiles([fileWithStatus.file]);
        if (uploadRes.files?.[0]?.url) {
          finalUrl = uploadRes.files[0].url;
        }
      } catch (uploadErr) {
        console.error('Initial upload failed', uploadErr);
      }

      const analyzed: AnalyzedFile = {
        id: fileWithStatus.id,
        name: fileWithStatus.file.name,
        size: fileWithStatus.file.size,
        type: '.' + fileWithStatus.file.name.split('.').pop()?.toLowerCase(),
        url: finalUrl,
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

      return analyzed;
    } catch (err) {
      console.error('File analysis failed:', err);
      return null;
    }
  };

  const processFiles = async (newFiles: File[]) => {
    // Check total file limit
    if (files.length + newFiles.length > MAX_FILES) {
      addNotification({
        type: 'error',
        title: 'Too many files',
        message: `Maximum ${MAX_FILES} files allowed per upload`,
      });
      return;
    }

    // Create file entries with validation
    const fileEntries: FileWithStatus[] = newFiles.map((file) => {
      const validation = validateFile(file);
      return {
        id: crypto.randomUUID(),
        file,
        status: validation.valid ? 'pending' : 'error',
        error: validation.error,
        progress: 0,
      };
    });

    setFiles((prev) => [...prev, ...fileEntries]);
    setIsProcessing(true);

    // Process valid files
    const validEntries = fileEntries.filter((f) => f.status === 'pending');
    
    for (const entry of validEntries) {
      setFiles((prev) =>
        prev.map((f) =>
          f.id === entry.id ? { ...f, status: 'analyzing' } : f
        )
      );

      const analyzed = await analyzeFile(entry);
      
      if (analyzed) {
        setFiles((prev) =>
          prev.map((f) =>
            f.id === entry.id
              ? { ...f, status: 'ready', analyzed, progress: 100 }
              : f
          )
        );
      }
    }

    setIsProcessing(false);
  };

  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    
    const droppedFiles = Array.from(e.dataTransfer.files);
    processFiles(droppedFiles);
  }, [files.length]);

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selectedFiles = Array.from(e.target.files || []);
    processFiles(selectedFiles);
    e.target.value = '';
  };

  const removeFile = (id: string) => {
    const file = files.find((f) => f.id === id);
    if (file?.analyzed?.geometryHash) {
      geometryHashes.current.delete(file.analyzed.geometryHash);
    }
    setFiles((prev) => prev.filter((f) => f.id !== id));
  };

  const handleContinue = () => {
    const readyFiles = files
      .filter((f) => f.status === 'ready' && f.analyzed)
      .map((f) => f.analyzed!);
    
    if (readyFiles.length === 0) {
      addNotification({
        type: 'error',
        title: 'No valid files',
        message: 'Please upload at least one valid file to continue',
      });
      return;
    }

    addFilesToJob(readyFiles);
    navigate('/job');
  };

  const readyCount = files.filter((f) => f.status === 'ready').length;
  const errorCount = files.filter((f) => f.status === 'error' || f.status === 'duplicate').length;

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      {/* Header */}
      <div className="animate-fade-in">
        <div className="flex items-center gap-3 mb-1">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
            <Upload className="h-5 w-5 text-primary" />
          </div>
          <h1 className="text-3xl font-bold text-foreground">Upload Parts</h1>
        </div>
        <p className="text-muted-foreground ml-[52px]">
          Upload your 3D files to get instant quotes
        </p>
      </div>

      {/* Upload Zone */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
        onClick={() => fileInputRef.current?.click()}
        className={cn(
          'relative border-2 border-dashed rounded-xl p-12 text-center cursor-pointer transition-all duration-300',
          isDragging
            ? 'border-primary bg-primary/5 scale-[1.02]'
            : 'border-border hover:border-primary/50 hover:bg-muted/30'
        )}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept={ACCEPTED_EXTENSIONS.join(',')}
          multiple
          onChange={handleFileSelect}
          className="hidden"
        />
        
        <div className={cn(
          'transition-transform duration-300',
          isDragging && 'scale-110'
        )}>
          <div className="mx-auto h-16 w-16 rounded-2xl bg-primary/10 flex items-center justify-center mb-4">
            <Upload className={cn(
              'h-8 w-8 text-primary transition-transform',
              isDragging && 'animate-bounce'
            )} />
          </div>
          <h3 className="text-lg font-semibold text-foreground">
            {isDragging ? 'Drop files here' : 'Drag & drop files'}
          </h3>
          <p className="text-muted-foreground mt-1">
            or click to browse
          </p>
        </div>

        {/* File info */}
        <div className="mt-6 flex items-center justify-center gap-6 text-xs text-muted-foreground">
          <span className="flex items-center gap-1">
            <Info className="h-3 w-3" />
            Max {MAX_FILES} files
          </span>
          <span>Max {MAX_FILE_SIZE / 1024 / 1024}MB each</span>
          <span>STL, STEP, 3MF, OBJ, IGES</span>
        </div>
      </div>

      {/* File List */}
      {files.length > 0 && (
        <div className="card-industrial overflow-hidden">
          <div className="p-4 border-b border-border flex items-center justify-between">
            <div className="flex items-center gap-4">
              <h2 className="font-semibold text-foreground">
                Files ({files.length})
              </h2>
              {readyCount > 0 && (
                <span className="text-xs text-success flex items-center gap-1">
                  <CheckCircle className="h-3 w-3" />
                  {readyCount} ready
                </span>
              )}
              {errorCount > 0 && (
                <span className="text-xs text-destructive flex items-center gap-1">
                  <AlertCircle className="h-3 w-3" />
                  {errorCount} errors
                </span>
              )}
            </div>
            <button
              onClick={() => {
                setFiles([]);
                geometryHashes.current.clear();
              }}
              className="text-xs text-muted-foreground hover:text-destructive transition-colors"
            >
              Clear All
            </button>
          </div>

          <div className="divide-y divide-border max-h-[400px] overflow-y-auto">
            {files.map((file) => (
              <div
                key={file.id}
                className={cn(
                  'flex items-center gap-4 p-4 transition-colors',
                  file.status === 'error' && 'bg-destructive/5',
                  file.status === 'duplicate' && 'bg-amber-500/5'
                )}
              >
                {/* Icon */}
                <div className={cn(
                  'h-10 w-10 rounded-lg flex items-center justify-center shrink-0',
                  file.status === 'ready' && 'bg-success/10 text-success',
                  file.status === 'analyzing' && 'bg-primary/10 text-primary',
                  file.status === 'pending' && 'bg-muted text-muted-foreground',
                  file.status === 'error' && 'bg-destructive/10 text-destructive',
                  file.status === 'duplicate' && 'bg-amber-500/10 text-amber-500'
                )}>
                  {file.status === 'analyzing' ? (
                    <Loader2 className="h-5 w-5 animate-spin" />
                  ) : file.status === 'ready' ? (
                    <CheckCircle className="h-5 w-5" />
                  ) : file.status === 'error' || file.status === 'duplicate' ? (
                    <AlertCircle className="h-5 w-5" />
                  ) : (
                    <FileText className="h-5 w-5" />
                  )}
                </div>

                {/* Info */}
                <div className="flex-1 min-w-0">
                  <p className="font-mono text-sm font-medium text-foreground truncate">
                    {file.file.name}
                  </p>
                  <div className="flex items-center gap-3 mt-0.5">
                    <span className="text-xs text-muted-foreground">
                      {(file.file.size / 1024 / 1024).toFixed(2)} MB
                    </span>
                    {file.analyzed && (
                      <>
                        <span className="text-xs text-muted-foreground">
                          {(file.analyzed.volumeMm3 / 1000).toFixed(1)} cm³
                        </span>
                        <span className="text-xs text-muted-foreground">
                          {file.analyzed.boundingBox.map((d) => d.toFixed(0)).join(' × ')} mm
                        </span>
                      </>
                    )}
                    {file.error && (
                      <span className="text-xs text-destructive">{file.error}</span>
                    )}
                  </div>
                  
                  {/* Progress bar */}
                  {file.status === 'analyzing' && (
                    <div className="mt-2 h-1 bg-muted rounded-full overflow-hidden">
                      <div
                        className="h-full bg-primary transition-all duration-300"
                        style={{ width: `${file.progress}%` }}
                      />
                    </div>
                  )}
                </div>

                {/* Remove button */}
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    removeFile(file.id);
                  }}
                  className="p-2 text-muted-foreground hover:text-destructive transition-colors"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Continue Button */}
      {files.length > 0 && (
        <div className="flex items-center justify-between">
          <p className="text-sm text-muted-foreground">
            {readyCount} file{readyCount !== 1 ? 's' : ''} ready to configure
          </p>
          <button
            onClick={handleContinue}
            disabled={readyCount === 0 || isProcessing}
            className="btn-primary group"
          >
            {isProcessing ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Processing...
              </>
            ) : (
              <>
                Continue to Configure
                <ArrowRight className="h-4 w-4 group-hover:translate-x-1 transition-transform" />
              </>
            )}
          </button>
        </div>
      )}
    </div>
  );
}
